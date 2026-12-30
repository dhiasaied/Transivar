import subprocess
import sys
from datetime import date, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from test_declarations import SAISIE
from test_documents import deposer
from transivar_server.modules.declarations.modeles import Declaration, Historique
from transivar_server.modules.documents.demo import _pdf
from transivar_server.modules.echeances.calcul import recalculer_perimes
from transivar_shared.acces import Role
from transivar_shared.declarations import Couloir, StatutDeclaration
from transivar_shared.risques import BAREME, CodeFacteur, Niveau

AUJOURDHUI = date.today()
S = StatutDeclaration


def dans(jours):
    return str(AUJOURDHUI + timedelta(days=jours))


@pytest.fixture
def ouvrir(connecter, dossier):
    """Dossier d'import avec, si une date est donnée, une expédition."""

    def creer(arrivee=None, reelle=None, **valeurs):
        cree = dossier(**valeurs)
        chemin = f"dossiers/{cree['id']}"
        if arrivee is not None or reelle is not None:
            voyage = {"mode": "maritime"}
            if arrivee is not None:
                voyage["arrivee_prevue"] = dans(arrivee)
            if reelle is not None:
                voyage["arrivee_reelle"] = dans(reelle)
            assert connecter().post(f"{chemin}/expeditions", json=voyage).status_code == 201
        return chemin

    return creer


@pytest.fixture
def declarer(connecter, marchandise, moteur):
    """Déclaration placée directement dans un état, avec les dates de ses états."""

    def creer(chemin, *etats, couloir=None, numero="D-1"):
        marchandise(chemin.split("/")[1])
        reponse = connecter().post(f"{chemin}/declarations", json=SAISIE)
        assert reponse.status_code == 201, reponse.text
        with Session(moteur) as session:
            declaration = session.get(Declaration, UUID(reponse.json()["id"]))
            for statut, ecart in etats:
                session.add(
                    Historique(
                        declaration_id=declaration.id,
                        statut=statut,
                        date_effet=AUJOURDHUI + timedelta(days=ecart),
                        auteur="test",
                    )
                )
                # Chaque ligne reçoit son propre instant, comme dans la réalité.
                session.flush()
                declaration.statut = statut
            declaration.numero, declaration.couloir = numero, couloir
            session.commit()

    return creer


def lire(client, chemin):
    reponse = client.get(f"{chemin}/risque")
    assert reponse.status_code == 200, reponse.text
    risque = reponse.json()
    return risque["score"], {f["code"]: f for f in risque["facteurs"]}


def poids(client, chemin):
    return {code: f["poids"] for code, f in lire(client, chemin)[1].items()}


def test_niveaux_sans_trou():
    attendus = {0: "aucun", 1: "faible", 24: "faible", 25: "moyen", 49: "moyen", 50: "eleve"}
    assert {s: Niveau.du_score(s).value for s in attendus} == attendus
    couverts = [s for n in Niveau for s in range(n.bornes[0], n.bornes[1] + 1)]
    assert couverts == list(range(101))
    assert set(BAREME) == set(CodeFacteur)


@pytest.mark.parametrize(
    ("jours", "attendu"),
    [
        (30, {"pieces": 15}),
        (14, {"pieces": 30}),
        (8, {"pieces": 30}),
        (7, {"pieces": 30, "declaration": 15}),
        (0, {"pieces": 30, "declaration": 15}),
        (-1, {"pieces": 30, "declaration": 30}),
    ],
)
def test_arrivee_qui_approche(connecter, ouvrir, jours, attendu):
    assert poids(connecter(), ouvrir(jours)) == attendu


def test_marchandise_arrivee_sans_declaration(connecter, ouvrir, marchandise):
    client, chemin = connecter(), ouvrir(reelle=0)
    facteur = lire(client, chemin)[1]["declaration"]
    assert facteur["poids"] == 30
    assert f"arrivée du {AUJOURDHUI:%d/%m/%Y}" in facteur["cause"]
    assert facteur["action"].startswith("Créer la déclaration")
    marchandise(chemin.split("/")[1])
    assert client.post(f"{chemin}/declarations", json=SAISIE).status_code == 201
    assert lire(client, chemin)[1]["declaration"]["action"].startswith("Terminer")


def test_export_suivi_au_depart(connecter, dossier):
    client = connecter()
    chemin = f"dossiers/{dossier(sens='export')['id']}"
    client.post(f"{chemin}/expeditions", json={"mode": "maritime", "depart_prevu": dans(3)})
    cause = lire(client, chemin)[1]["declaration"]["cause"]
    assert cause == f"Aucune déclaration déposée, départ prévu le {_fr(3)}."


def _fr(jours):
    return f"{AUJOURDHUI + timedelta(days=jours):%d/%m/%Y}"


def test_pieces_deposees_une_a_une(connecter, ouvrir):
    client, chemin = connecter(), ouvrir(30)
    a_deposer = [
        p["code"]
        for p in client.get(f"{chemin}/documents").json()["pieces"]
        if p["obligatoire"] and p["avant_depot"]
    ]
    scores, dossier = [], {"id": chemin.split("/")[1]}
    for code in a_deposer:
        depot = deposer(client, dossier, {"type": code}, f"{code}.pdf", _pdf(code))
        assert depot.status_code in (200, 201), depot.text
        scores.append(poids(client, chemin).get("pieces", 0))
    # Quatre pièces sont attendues, trois au plus sont comptées.
    assert scores == [15, 10, 5, 0]
    assert lire(client, chemin) == (0, {})


def test_couloir_et_lenteur(connecter, ouvrir, declarer):
    client = connecter()
    for _ in range(5):
        declarer(ouvrir(), (S.DEPOSEE, -40), (S.CONTROLE, -39), (S.LIQUIDEE, -36), (S.BAE, -30))
    chemin = ouvrir(reelle=-12)
    declarer(chemin, (S.DEPOSEE, -11), (S.CONTROLE, -5), couloir=Couloir.ROUGE, numero="D-77")
    facteurs = lire(client, chemin)[1]
    assert facteurs["couloir"]["poids"] == 25
    # Trois jours d'habitude : cinq ne suffisent pas, six oui.
    assert "lenteur" not in facteurs
    lent = ouvrir(reelle=-12)
    declarer(lent, (S.DEPOSEE, -11), (S.CONTROLE, -6), couloir=Couloir.ORANGE, numero="D-78")
    facteurs = lire(client, lent)[1]
    assert facteurs["couloir"]["poids"] == 10
    assert facteurs["lenteur"]["cause"] == (
        f"Déclaration D-78 dans l'état « En contrôle » depuis le {_fr(-6)}, "
        "contre 3 jours d'habitude."
    )
    assert "Relancer le bureau de douane" in facteurs["lenteur"]["action"]


def test_pas_d_habitude_sans_assez_de_passages(connecter, ouvrir, declarer):
    for _ in range(4):
        declarer(ouvrir(), (S.DEPOSEE, -40), (S.CONTROLE, -39))
    chemin = ouvrir()
    declarer(chemin, (S.DEPOSEE, -30))
    assert "lenteur" not in poids(connecter(), chemin)


def test_litige(connecter, ouvrir, declarer):
    chemin = ouvrir(reelle=-5)
    declarer(chemin, (S.DEPOSEE, -4), (S.LITIGE, -2), couloir=Couloir.ROUGE)
    facteurs = lire(connecter(), chemin)[1]
    assert facteurs["litige"]["poids"] == 40
    assert _fr(-2) in facteurs["litige"]["cause"]
    assert "couloir" not in facteurs


def test_bon_a_enlever_obtenu(connecter, ouvrir, declarer):
    chemin = ouvrir(reelle=-5)
    declarer(chemin, (S.DEPOSEE, -4), (S.BAE, -1), couloir=Couloir.ROUGE)
    assert "couloir" not in poids(connecter(), chemin)


def test_controle_technique(connecter, ouvrir, marchandise):
    client, chemin = connecter(), ouvrir(30)
    marchandise(chemin.split("/")[1], designation="Radiateur", controle_technique=True)
    facteur = lire(client, chemin)[1]["controle"]
    assert (facteur["poids"], "Radiateur" in facteur["cause"]) == (20, True)
    reponse = client.put(f"{chemin}/etapes/CONTROLE_TECHNIQUE", json={"fait_le": dans(0)})
    assert reponse.status_code == 200
    assert "controle" not in poids(client, chemin)


@pytest.mark.parametrize(("decharge", "attendu"), [(-15, 35), (-5, 20), (0, None)])
def test_franchise(connecter, ouvrir, decharge, attendu):
    client, chemin = connecter(), ouvrir()
    corps = {"numero": "MSCU6639870", "type": "40HC", "franchise_jours": 7}
    client.post(f"{chemin}/conteneurs", json=corps | {"dechargement": dans(decharge)})
    assert poids(client, chemin).get("franchise") == attendu


def test_delai_reglementaire(connecter, ouvrir):
    client, chemin = connecter(), ouvrir()
    client.put(f"{chemin}/etapes/DOMICILIATION", json={"fait_le": dans(-200)})
    facteur = lire(client, chemin)[1]["delai"]
    assert facteur["poids"] == 20
    assert "Fin de validité du titre domicilié" in facteur["cause"]


def test_echeance_personnelle_hors_score(connecter, ouvrir):
    client, chemin = connecter(), ouvrir()
    avant = lire(client, chemin)
    client.post(f"{chemin}/echeances", json={"libelle": "Rappeler", "date_limite": dans(-3)})
    assert lire(client, chemin) == avant


def test_score_plafonne_et_toujours_explique(connecter, ouvrir, marchandise, moteur):
    client, chemin = connecter(), ouvrir(reelle=-20)
    marchandise(chemin.split("/")[1], controle_technique=True)
    corps = {"numero": "MSCU6639870", "type": "40HC", "franchise_jours": 7}
    client.post(f"{chemin}/conteneurs", json=corps | {"dechargement": dans(-19)})
    score, facteurs = lire(client, chemin)
    assert (score, sum(f["poids"] for f in facteurs.values())) == (100, 115)
    assert all(f["cause"].strip() and f["action"].strip() for f in facteurs.values())
    for colonne in ("cause", "action"):
        with moteur.begin() as connexion, pytest.raises(IntegrityError):
            connexion.execute(text(f"UPDATE facteur_risque SET {colonne} = ' '"))  # noqa: S608


def test_dossier_annule_sans_risque(connecter, ouvrir):
    client, chemin = connecter(), ouvrir(-3)
    assert lire(client, chemin)[0] == 60
    version = client.get(chemin).json()["version"]
    corps = {"statut": "annule", "motif": "Commande annulée"}
    assert client.post(f"{chemin}/statut?version={version}", json=corps).status_code == 200
    assert lire(client, chemin) == (0, {})
    assert client.get("risques").json()["total"] == 0


def test_liste_filtre_et_agence(connecter, ouvrir):
    haut, bas = ouvrir(-3), ouvrir(30)
    lecteur = connecter(Role.AGENT)
    page = lecteur.get("risques").json()
    assert [f"dossiers/{e['dossier_id']}" for e in page["elements"]] == [haut, bas]
    assert all(f["cause"] and f["action"] for e in page["elements"] for f in e["facteurs"])
    assert lecteur.get("risques/compte").json() == {"eleves": 1, "moyens": 0, "faibles": 1}
    filtres = lecteur.get("risques", params={"niveau": "eleve"}).json()
    assert [f"dossiers/{e['dossier_id']}" for e in filtres["elements"]] == [haut]
    assert lecteur.get("risques", params={"q": "client test"}).json()["total"] == 2
    assert lecteur.get("risques", params={"q": "inconnu"}).json()["total"] == 0
    tableau = lecteur.get("tableau-de-bord").json()
    assert tableau["risques"]["eleves"] == 1
    assert [e["score"] for e in tableau["a_risque"]] == [60, 15]

    voisin = connecter(Role.AGENT, "SFX")
    assert voisin.get("risques").json()["total"] == 0
    assert voisin.get("risques/compte").json()["eleves"] == 0
    assert voisin.get(f"{haut}/risque").status_code == 404


def _vieillir(moteur, requete, **valeurs):
    with moteur.begin() as connexion:
        connexion.execute(text(requete), valeurs)
        connexion.execute(text("UPDATE calcul_echeances SET calcule_le = '2020-01-01'"))


def test_reevalue_chaque_jour_sans_reveiller_les_postes(connecter, ouvrir, moteur):
    client, chemin = connecter(), ouvrir(10)
    assert poids(client, chemin) == {"pieces": 30}

    def numero():
        with moteur.connect() as connexion:
            return connexion.scalar(text("SELECT max(numero) FROM changement"))

    def recalculer():
        with Session(moteur) as session:
            assert recalculer_perimes(session) == 1
            session.commit()

    avant = numero()
    _vieillir(moteur, "SELECT 1")
    recalculer()
    assert numero() == avant
    # Quatre jours ont passé : la même arrivée est maintenant à six jours.
    _vieillir(moteur, "UPDATE expedition SET arrivee_prevue = :j", j=AUJOURDHUI + timedelta(6))
    recalculer()
    assert poids(client, chemin) == {"pieces": 30, "declaration": 15}
    assert numero() > avant


def test_copie_du_poste(connecter, ouvrir):
    client, chemin = connecter(), ouvrir(-3)
    paquets = client.get("synchronisation/changements").json()
    copie = next(p for p in paquets["dossiers"] if chemin.endswith(p["dossier"]["id"]))
    assert copie["risque"] == client.get(f"{chemin}/risque").json()


def test_commandes_evaluent_aussi_le_risque():
    """Un dossier écrit hors de l'API, par les données de démonstration, est évalué aussi."""
    programme = (
        "from transivar_server import commandes;"
        "from transivar_server.modules.echeances.calcul import APRES_CALCUL;"
        "print(len(APRES_CALCUL))"
    )
    lu = subprocess.run([sys.executable, "-c", programme], capture_output=True, text=True)  # noqa: S603
    assert lu.stdout.strip() == "1", lu.stderr


def test_demonstration(connecter, ouvrir, moteur):
    from transivar_server.modules.risques.demo import creer_risques

    ouvrir()
    with Session(moteur) as session:
        assert creer_risques(session) == 3
        session.commit()
    with Session(moteur) as session:
        assert creer_risques(session) == 0
    scores = {
        e["score"]: {f["code"] for f in e["facteurs"]}
        for e in connecter().get("risques").json()["elements"]
    }
    # Sans dossiers passés, aucune durée n'est habituelle.
    assert {65: {"pieces", "declaration", "controle"}, 25: {"couloir"}}.items() <= scores.items()
