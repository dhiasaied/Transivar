"""Un vrai poste face au vrai serveur : coupure, reprise et conflit, de bout en bout."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from conftest import MOT_DE_PASSE
from sqlalchemy import text
from starlette.testclient import TestClient
from transivar_desktop.noyau.client_api import ErreurApi, ServeurInjoignable, SessionExpiree
from transivar_desktop.noyau.hors_ligne import ClientPoste
from transivar_server.modules.documents.demo import _pdf
from transivar_shared.acces import AgenceLecture, DemandeConnexion, Role
from transivar_shared.commun import Page
from transivar_shared.documents import DocumentLecture, DocumentSaisie, DocumentsDossier
from transivar_shared.dossiers import (
    ConteneurSaisie,
    DossierCreation,
    DossierLecture,
    DossierResume,
    DossierSaisie,
    MarchandiseSaisie,
    Note,
)
from transivar_shared.echeances import CompteAlertes
from transivar_shared.tiers import TiersLecture, TiersSaisie


class Reseau(httpx.BaseTransport):
    """Relie le poste au serveur ; peut couper avant l'envoi ou avant la réponse."""

    def __init__(self, serveur):
        self._serveur = serveur
        self.coupe = False
        # Nombre de réponses à perdre après leur traitement par le serveur.
        self.reponses_perdues = 0
        # Coupe après ce nombre d'opérations transmises.
        self.operations_avant_coupure = None

    def handle_request(self, requete):
        if self.coupe:
            raise httpx.ConnectError("coupé", request=requete)
        if requete.url.path.endswith("/operations") and self.operations_avant_coupure is not None:
            if self.operations_avant_coupure == 0:
                self.coupe, self.operations_avant_coupure = True, None
                raise httpx.ConnectError("coupé", request=requete)
            self.operations_avant_coupure -= 1
        recue = self._serveur.handle_request(requete)
        reponse = httpx.Response(
            recue.status_code, headers=recue.headers.items(), content=recue.read()
        )
        if self.reponses_perdues and requete.method != "GET":
            self.reponses_perdues -= 1
            self.coupe = True
            raise httpx.ReadTimeout("réponse perdue", request=requete)
        return reponse


@pytest.fixture
def poste(app, connecter, tmp_path):
    ouverts = []

    def ouvrir(role=Role.AGENT, nom="a", en_ligne=True):
        email = connecter(role).jetons["profil"]["email"]
        reseau = Reseau(TestClient(app)._transport)
        client = ClientPoste("http://testserver", tmp_path / nom, reseau)
        client.reseau, client.email = reseau, email
        ouverts.append(client)
        reseau.coupe = not en_ligne
        client.connecter(DemandeConnexion(email=email, mot_de_passe=MOT_DE_PASSE))
        if en_ligne:
            assert client.synchroniser() is not None
        return client

    yield ouvrir
    for client in ouverts:
        client.reseau.coupe = True
        client.deconnecter()


def lire(client, dossier):
    return client.lire(f"/dossiers/{dossier['id']}", DossierLecture)


def saisie(modele, lecture, **valeurs):
    champs = {c: getattr(lecture, c) for c in modele.model_fields if hasattr(lecture, c)}
    return modele(**champs | valeurs)


def modifier_dossier(client, dossier, **valeurs):
    d = lire(client, dossier)
    correspondant = d.correspondant.id if d.correspondant else None
    corps = saisie(
        DossierSaisie, d, client_id=d.client.id, correspondant_id=correspondant, **valeurs
    )
    chemin = f"/dossiers/{d.id}"
    return client.envoyer("PUT", chemin, DossierLecture, corps, version=d.version)


def modifier_article(client, dossier, **valeurs):
    d = lire(client, dossier)
    corps = saisie(MarchandiseSaisie, d.marchandises[0], **valeurs)
    chemin = f"/dossiers/{d.id}/marchandises/{d.marchandises[0].id}"
    client.envoyer("PUT", chemin, dict, corps, version=d.marchandises[0].version)


def test_consultation_pendant_une_coupure(poste, dossier, marchandise):
    cree = dossier()
    marchandise(cree["id"])
    client = poste()
    client.reseau.coupe = True
    assert lire(client, cree).marchandises[0].designation == "Tissu"
    assert client.local
    page = client.lire("/dossiers", Page[DossierResume], q="CLIENT", statut="ouvert", page=1)
    assert [d.numero for d in page.elements] == [cree["numero"]]
    assert client.lire("/dossiers", Page[DossierResume], sens="export").total == 0
    assert client.lire("/tiers", Page[TiersLecture], genre="transporteur").total == 1
    assert client.lire("/tiers", Page[TiersLecture], genre="fournisseur").total == 0
    assert client.lire(f"/dossiers/{cree['id']}/documents", DocumentsDossier).pieces
    assert [a.code for a in client.lire("/agences", list[AgenceLecture])] == ["TUN"]
    with pytest.raises(ServeurInjoignable, match="avec une connexion"):
        client.lire("/echeances/compte", CompteAlertes)
    with pytest.raises(ServeurInjoignable, match="demande une connexion"):
        client.envoyer("DELETE", f"/dossiers/{cree['id']}/notes/x", type(None))


def test_travail_complet_sans_connexion_puis_reprise(poste, connecter, agences, tmp_path):
    client = poste()
    client.reseau.coupe = True
    client.passer_en_local()
    tiers = client.envoyer(
        "POST", "/tiers", TiersLecture, TiersSaisie(raison_sociale="Nouveau", est_client=True)
    )
    creation = DossierCreation(
        agence_id=agences["TUN"], sens="import", mode="maritime", client_id=tiers.id
    )
    d = client.envoyer("POST", "/dossiers", DossierLecture, creation)
    assert d.numero.startswith("Provisoire-") and d.client.raison_sociale == "Nouveau"  # noqa: PT018
    chemin = f"/dossiers/{d.id}"
    boite = ConteneurSaisie(numero="MSCU6639870", type="40HC")
    client.envoyer("POST", f"{chemin}/conteneurs", dict, boite)
    conteneur = client.lire(chemin, DossierLecture).conteneurs[0]
    article = MarchandiseSaisie(
        designation="Fil", quantite="2", valeur="3", conteneurs=[conteneur.id]
    )
    client.envoyer("POST", f"{chemin}/marchandises", dict, article)
    modifier_article(client, {"id": d.id}, designation="Fil bleu")
    client.envoyer("POST", f"{chemin}/notes", type(None), Note(texte="Appeler"))
    fichier = _pdf("hors ligne")
    client.envoyer(
        "POST",
        f"{chemin}/documents",
        DocumentLecture,
        fichiers={"fichier": ("facture.pdf", fichier)},
        formulaire={"donnees": DocumentSaisie(type="FACTURE_COMMERCIALE").model_dump_json()},
    )
    etat = client.lire(f"{chemin}/documents", DocumentsDossier)
    assert etat.provisoire
    version = f"{chemin}/documents/{etat.documents[0].id}/versions/1"
    assert client.telecharger(version) == fichier
    assert f"Dossier {d.numero}" in [s.libelle for s in client.copie.saisies()]
    # La modification a complété l'ajout de la marchandise, qui n'était pas parti.
    assert len(client.copie.saisies()) == 6

    # L'application est fermée puis rouverte, toujours sans serveur.
    client.deconnecter()
    client = poste(en_ligne=False)
    assert client.local
    assert client.lire(chemin, DossierLecture).marchandises[0].designation == "Fil bleu"

    # Le serveur revient : il faut d'abord se reconnecter, sans rien perdre.
    client.reseau.coupe = False
    assert client.synchroniser() is None
    assert client.a_reconnecter
    client.connecter(DemandeConnexion(email=client.email, mot_de_passe=MOT_DE_PASSE))
    assert client.local
    bilan = client.synchroniser()
    assert (bilan.envoyees, bilan.fusionnees) == (6, 0)
    assert not client.local
    assert client.copie.saisies() == []
    assert bilan.numeros[0][0] == d.numero

    lu = connecter().get(chemin).json()
    assert lu["numero"] == bilan.numeros[0][1]
    assert lu["marchandises"][0]["conteneurs"] == [str(conteneur.id)]
    assert "Écrite sans connexion" in str(lu["evenements"])
    client.reseau.coupe = True
    d = client.lire(chemin, DossierLecture)
    assert (d.numero, len(d.marchandises), len(d.evenements)) == (
        lu["numero"],
        1,
        len(lu["evenements"]),
    )
    etat = client.lire(f"{chemin}/documents", DocumentsDossier)
    assert not etat.provisoire
    assert any(p.obligatoire for p in etat.pieces)


def test_reponse_perdue_ne_double_rien(poste, dossier, connecter):
    cree = dossier()
    client = poste()
    lire(client, cree)
    client.reseau.reponses_perdues = 1
    client.envoyer("POST", f"/dossiers/{cree['id']}/notes", type(None), Note(texte="Unique"))
    assert client.local
    assert len(client.copie.saisies()) == 1
    client.reseau.coupe = False
    assert client.synchroniser().envoyees == 1
    client.reseau.reponses_perdues = 1
    modifier_dossier(client, cree, reference_client="CMD-1")
    client.reseau.coupe = False
    client.synchroniser()
    lu = connecter().get(f"dossiers/{cree['id']}").json()
    assert [e["texte"] for e in lu["evenements"]].count("Unique") == 1
    assert (lu["reference_client"], lu["version"]) == ("CMD-1", 2)
    assert client.copie.saisies() == []


def test_coupure_pendant_la_reprise(poste, dossier, connecter):
    cree = dossier()
    client = poste()
    client.reseau.coupe = True
    for n in range(4):
        client.envoyer("POST", f"/dossiers/{cree['id']}/notes", type(None), Note(texte=f"n{n}"))
    client.reseau.coupe, client.reseau.operations_avant_coupure = False, 2
    assert client.synchroniser() is None
    assert client.local
    assert len(client.copie.saisies()) == 2
    # Les notes déjà envoyées restent visibles jusqu'à la prochaine réception.
    assert len([e for e in lire(client, cree).evenements if e.texte.startswith("n")]) == 4
    client.reseau.coupe = False
    assert client.synchroniser().envoyees == 2
    textes = [e["texte"] for e in connecter().get(f"dossiers/{cree['id']}").json()["evenements"]]
    assert sorted(t[:2] for t in textes if t.startswith("n")) == ["n0", "n1", "n2", "n3"]


def test_deux_postes_champs_differents_fusionnent(poste, dossier):
    cree = dossier()
    a, b = poste(nom="a"), poste(Role.ADMINISTRATEUR, nom="b")
    a.reseau.coupe = True
    modifier_dossier(a, cree, reference_client="CMD-7")
    modifier_dossier(b, cree, incoterm="FOB")
    a.reseau.coupe = False
    assert a.synchroniser().fusionnees == 1
    d = lire(b, cree)
    assert (d.reference_client, d.incoterm) == ("CMD-7", "FOB")


@pytest.mark.parametrize(("garder_poste", "attendu"), [(True, "Rouge"), (False, "Bleu")])
def test_conflit_montre_les_deux_valeurs(
    poste, dossier, marchandise, connecter, garder_poste, attendu
):
    cree = dossier()
    marchandise(cree["id"])
    a, b = poste(nom="a"), poste(Role.ADMINISTRATEUR, nom="b")
    a.reseau.coupe = True
    modifier_article(a, cree, designation="Rouge", colis=5)
    modifier_article(b, cree, designation="Bleu")
    a.reseau.coupe = False
    assert a.synchroniser().envoyees == 0
    # Le poste continue en ligne ; la saisie attend une décision.
    assert not a.local
    (attente,) = a.copie.saisies()
    (conflit,) = attente.conflits
    assert attente.etat == "conflit"
    assert (conflit.base, conflit.serveur, conflit.poste) == ("Tissu", "Bleu", "Rouge")
    assert lire(a, cree).marchandises[0].designation == "Bleu"

    a.copie.trancher(attente, lambda champ: garder_poste)
    assert a.synchroniser().envoyees == 1
    article = lire(b, cree).marchandises[0]
    assert (article.designation, article.colis) == (attendu, 5)
    assert a.copie.saisies() == []
    actions = [x["action"] for x in connecter().get("audit").json()["elements"]]
    assert "conflit_resolu" in actions


def test_saisie_refusee_gardee_puis_abandonnee(poste, dossier, connecter):
    cree = dossier()
    client = poste()
    client.reseau.coupe = True
    client.envoyer("POST", f"/dossiers/{cree['id']}/notes", type(None), Note(texte="Tard"))
    connecter().post(
        f"dossiers/{cree['id']}/statut",
        params={"version": cree["version"]},
        json={"statut": "annule", "motif": "Erreur"},
    )
    client.reseau.coupe = False
    assert client.synchroniser().envoyees == 0
    (refusee,) = client.copie.saisies()
    assert refusee.etat == "refus"
    assert "annulé" in refusee.message.lower()
    client.copie.abandonner(refusee.operation)
    assert client.copie.saisies() == []


def test_creation_refusee_retient_ce_qui_en_depend(poste, agences, connecter, moteur):
    client = poste()
    client.reseau.coupe = True
    client.passer_en_local()
    fiche = TiersSaisie(raison_sociale="X", est_client=True)
    tiers = client.envoyer("POST", "/tiers", TiersLecture, fiche)
    creation = DossierCreation(
        agence_id=agences["TUN"], sens="import", mode="aerien", client_id=tiers.id
    )
    d = client.envoyer("POST", "/dossiers", DossierLecture, creation)
    client.envoyer("POST", f"/dossiers/{d.id}/notes", type(None), Note(texte="a"))
    premiere = client.copie.saisies()[0]
    client.copie.refuser(premiere.operation, "Refusée")
    assert [s.bloquee for s in client.copie.saisies()] == [False, True, True]
    client.reseau.coupe = False
    assert client.synchroniser().envoyees == 0
    client.copie.reessayer(premiere.operation)
    assert client.synchroniser().envoyees == 3


def test_donnees_illisibles_sans_la_cle(poste, dossier, tmp_path):
    dossier()
    client = poste()
    octets = client.copie.fichier.read_bytes()
    assert b"Client test" not in octets
    assert b"SQLite format" not in octets
    assert b"dossier" not in octets
    assert MOT_DE_PASSE.encode() not in client.copie.fichier.with_suffix(".cle").read_bytes()


def test_connexion_sans_serveur_controlee(poste, dossier):
    dossier()
    client = poste()
    client.deconnecter()
    client.reseau.coupe = True

    def essayer(mot_de_passe=MOT_DE_PASSE, email=client.email):
        return client.connecter(DemandeConnexion(email=email, mot_de_passe=mot_de_passe))

    with pytest.raises(ServeurInjoignable, match="première connexion"):
        essayer(email="autre@test.tn")
    with pytest.raises(ErreurApi, match="incorrect"):
        essayer("faux")
    assert essayer().email == client.email
    client.deconnecter()
    for _ in range(5):
        with pytest.raises(ErreurApi):
            essayer("faux")
    with pytest.raises(ErreurApi, match="Trop d'essais"):
        essayer()
    # Une connexion au serveur lève le blocage.
    client.reseau.coupe = False
    essayer()
    client.deconnecter()
    client.reseau.coupe = True
    essayer()


@pytest.mark.parametrize("decalage", [timedelta(days=8), timedelta(hours=-2)])
def test_copie_trop_ancienne_ou_horloge_reculee(poste, dossier, decalage):
    dossier()
    client = poste()
    client.copie.noter(synchronisee_le=(datetime.now(UTC) - decalage).isoformat())
    client.reseau.coupe = True
    with pytest.raises(ServeurInjoignable):
        client.lire("/dossiers", Page[DossierResume])
    assert not client.local
    client.deconnecter()
    with pytest.raises(ErreurApi, match="trop ancienne"):
        client.connecter(DemandeConnexion(email=client.email, mot_de_passe=MOT_DE_PASSE))


def test_copie_illisible_mise_de_cote(poste, dossier):
    dossier()
    client = poste()
    fichier = client.copie.fichier
    client.deconnecter()
    fichier.write_bytes(b"x" * 4096)
    client.connecter(DemandeConnexion(email=client.email, mot_de_passe=MOT_DE_PASSE))
    assert client.copie is not None
    client.synchroniser()
    assert client.copie.utilisable
    assert len(list(fichier.parent.glob("*.illisible"))) == 2


def test_compte_bancaire_jamais_efface_ni_copie(poste, connecter):
    rib = "0401810400369123" + "42"
    rib += f"{97 - int(rib) * 100 % 97:02d}"
    fiche = {"raison_sociale": "Banque", "est_client": True, "rib": rib}
    id_ = connecter().post("tiers", json=fiche).json()["id"]
    client = poste()
    assert client.lire("/tiers", Page[TiersLecture], page=1).elements[0].rib == rib
    client.reseau.coupe = True
    t = client.lire(f"/tiers/{id_}", TiersLecture)
    assert t.rib == f"•••• {rib[-4:]}"
    corps = saisie(TiersSaisie, t.model_copy(update={"rib": None}), ville="Sfax")
    client.envoyer("PUT", f"/tiers/{id_}", TiersLecture, corps, version=t.version)
    client.reseau.coupe = False
    client.synchroniser()
    # Fiche ouverte sans connexion, enregistrée après son retour.
    corps.ville = "Sousse"
    version = client.copie.element("tiers", id_)["version"]
    client.envoyer("PUT", f"/tiers/{id_}", TiersLecture, corps, version=version, depuis_copie=True)
    client.synchroniser()
    lu = connecter().get(f"tiers/{id_}").json()
    assert (lu["rib"], lu["ville"]) == (rib, "Sousse")


def test_fiche_changee_depuis_son_ouverture(poste, dossier):
    cree = dossier()
    client = poste()
    d = lire(client, cree)
    client.reseau.coupe = True
    corps = saisie(DossierSaisie, d, client_id=d.client.id)
    with pytest.raises(ErreurApi, match="rouvrez"):
        client.envoyer("PUT", f"/dossiers/{d.id}", DossierLecture, corps, version=d.version + 1)


def test_base_du_serveur_arretee(poste, dossier, app, monkeypatch):
    cree = dossier()
    client = poste()
    client.reseau._serveur = httpx.MockTransport(lambda _: httpx.Response(503))
    assert lire(client, cree).numero == cree["numero"]
    assert client.local


def test_session_fermee_en_ligne(poste, dossier, proprietaire):
    dossier()
    client = poste()
    with proprietaire.begin() as base:
        base.execute(text("UPDATE session_utilisateur SET revoquee_le = now()"))
    with pytest.raises(SessionExpiree):
        client.synchroniser()


def test_usage_interdit_efface_la_copie(poste, dossier, monkeypatch):
    from transivar_server.config import lire_configuration

    cree = dossier()
    client = poste()
    monkeypatch.setenv("TRANSIVAR_HORS_LIGNE_JOURS", "0")
    lire_configuration.cache_clear()
    client.synchroniser()
    assert client.copie.element("dossier", cree["id"]) is None
    assert not client.copie.utilisable
    monkeypatch.undo()
    lire_configuration.cache_clear()
