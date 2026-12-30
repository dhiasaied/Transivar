from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from test_documents import deposer
from transivar_server.modules.declarations.calcul import Article, calculer, repartir
from transivar_server.modules.declarations.tarif import COLONNES
from transivar_server.modules.documents.demo import _pdf
from transivar_server.noyau.excel import ecrire_classeur
from transivar_shared.acces import Role
from transivar_shared.declarations import StatutDeclaration
from transivar_shared.regles import Taxe

JOUR = str(date.today())
SAISIE = {
    "regime": "CONSOMMATION",
    "bureau": "Radès",
    "date_reference": JOUR,
    "taux_change": "2",
}
TARIF = {"code": "52081100", "libelle": "Tissu", "taux_dd": "20", "taux_tva": "19", "fodec": True}


@pytest.fixture
def dossier_pret(connecter, dossier, marchandise):
    """Dossier avec une marchandise de 500 au taux de change 2, soit 1 000 dinars."""

    def preparer(tarif=TARIF, **valeurs):
        if tarif:
            connecter().post("tarif", json=tarif)
        cree = dossier(**valeurs)
        marchandise(cree["id"], valeur="500")
        return f"dossiers/{cree['id']}"

    return preparer


class Dossier:
    """Enchaîne les actions sur une déclaration, comme le ferait un poste."""

    def __init__(self, client, chemin, **valeurs):
        self.client, self.chemin = client, chemin
        reponse = client.post(f"{chemin}/declarations", json=SAISIE | valeurs)
        assert reponse.status_code == 201, reponse.text
        self.etat = reponse.json()

    def appeler(self, methode, suite="", corps=None, **parametres):
        parametres = {"version": self.etat["version"]} | parametres
        chemin = f"{self.chemin}/declarations/{self.etat['id']}{suite}"
        reponse = self.client.request(methode, chemin, params=parametres, json=corps)
        if reponse.status_code == 200:
            self.etat = reponse.json()
        return reponse

    def valider(self, accepter=True):
        numero = self.etat["calculs"][0]["numero"]
        return self.appeler("POST", "/valider", {"calcul": numero, "regles_acceptees": accepter})

    def passer(self, statut, **valeurs):
        return self.appeler("POST", "/statut", {"statut": statut, "date_effet": JOUR} | valeurs)


def montants(calcul):
    return {t["code"]: Decimal(t["montant"]) for t in calcul["resultat"]["taxes"]}


def test_calcul_complet(connecter, dossier_pret):
    declaration = Dossier(connecter(Role.DECLARANT), dossier_pret())
    assert declaration.appeler("POST", "/calculer").status_code == 200
    calcul = declaration.etat["calculs"][0]
    # DD 20 % ; FODEC 1 % de 1 200 ; TVA 19 % de 1 212 ; RPD 3 % de 442,280.
    assert {c: str(m) for c, m in montants(calcul).items() if m} == {
        "DD": "200.000",
        "FODEC": "12.000",
        "TVA": "230.280",
        "RPD": "13.268",
    }
    assert calcul["resultat"]["total"] == "455.548"
    assert calcul["resultat"]["valeur_douane"] == "1000.000"


def test_client_non_assujetti_et_minimum(connecter, dossier_pret):
    client = connecter()
    chemin = dossier_pret(TARIF | {"taux_dd": "0", "fodec": False})
    tiers = client.get(chemin).json()["client"]["id"]
    fiche = {"raison_sociale": "Client test", "est_client": True, "assujetti_tva": False}
    assert client.put(f"tiers/{tiers}?version=1", json=fiche).status_code == 200
    declaration = Dossier(client, chemin)
    declaration.appeler("POST", "/calculer")
    resultat = montants(declaration.etat["calculs"][0])
    assert (resultat["TVA"], resultat["MAJORATION_TVA"]) == (Decimal(190), Decimal("47.5"))
    # 3 % de 237,500 donnent 7,125 : le minimum de 10 dinars s'applique.
    assert resultat["RPD"] == 10


def test_repartition_des_frais_sans_perte():
    parts = repartir(Decimal("100.000"), [Decimal(1)] * 3)
    assert [str(p) for p in parts] == ["33.333", "33.333", "33.334"]


def test_arrondi_au_millime_superieur():
    article = Article(
        uuid4(),
        "A",
        "1",
        Decimal("0.005"),
        Decimal(1),
        Decimal(1),
        Decimal(10),
        Decimal(0),
        Decimal(0),
        False,
        False,
    )
    taxe = Taxe(code="DD", libelle="DD", formule="VD * taux_dd / 100")
    resultat = calculer([article], [taxe], Decimal(1), Decimal(0), True, True, [])
    assert str(resultat.total) == "0.001"


@pytest.mark.parametrize(
    ("dossier_valeurs", "regime"),
    [({}, "ENTREPOT"), ({"sens": "export"}, "EXPORTATION")],
)
def test_sans_droits(connecter, dossier_pret, dossier_valeurs, regime):
    declaration = Dossier(connecter(), dossier_pret(**dossier_valeurs), regime=regime)
    declaration.appeler("POST", "/calculer")
    resultat = declaration.etat["calculs"][0]["resultat"]
    assert (resultat["total"], resultat["valeur_douane"]) == ("0", "1000.000")
    assert resultat["avertissements"]


def test_donnees_manquantes_signalees(connecter, dossier_pret):
    declaration = Dossier(connecter(), dossier_pret(tarif=None))
    refus = declaration.appeler("POST", "/calculer").json()
    assert "taux de droit de douane" in refus["details"][0]["message"]
    ligne = declaration.etat["lignes"][0]
    taux = {"taux_dd": "5", "taux_tva": "7"}
    declaration.appeler("PUT", f"/lignes/{ligne['id']}", taux, version_ligne=ligne["version"])
    assert declaration.appeler("POST", "/calculer").status_code == 200


def test_saisies_refusees(connecter, dossier_pret, dossier):
    client, chemin = connecter(), dossier_pret()
    for changement, champ in (
        ({"regime": "EXPORTATION"}, "regime"),
        ({"date_reference": "2019-01-01"}, "date_reference"),
        ({"taux_change": "0"}, "taux_change"),
    ):
        reponse = client.post(f"{chemin}/declarations", json=SAISIE | changement).json()
        assert reponse["details"][0]["champ"] == champ
    vide = f"dossiers/{dossier()['id']}/declarations"
    assert client.post(vide, json=SAISIE).json()["code"] == "regle_metier"


def test_calcul_perime_non_validable(connecter, dossier_pret, marchandise):
    client = connecter()
    chemin = dossier_pret()
    declaration = Dossier(client, chemin)
    declaration.appeler("POST", "/calculer")
    assert declaration.valider(accepter=False).json()["code"] == "regle_metier"
    modifiee = SAISIE | {"fret": "50"}
    declaration.appeler("PUT", "", modifiee)
    assert declaration.etat["calculs"][0]["perime"]
    assert declaration.valider().status_code == 409

    declaration.appeler("POST", "/calculer")
    marchandise(chemin.split("/")[1], designation="Ajout")
    assert declaration.valider().status_code == 409
    assert declaration.appeler("POST", "/calculer").status_code == 409
    declaration.appeler("POST", "/reprendre")
    assert len(declaration.etat["lignes"]) == 2
    declaration.appeler("POST", "/calculer")
    assert declaration.valider().json()["calculs"][0]["valide_par"]
    assert [c["numero"] for c in declaration.etat["calculs"]] == [3, 2, 1]


def test_reprise_garde_les_taux_saisis(connecter, dossier_pret):
    client = connecter()
    chemin = dossier_pret()
    declaration = Dossier(client, chemin)
    ligne = declaration.etat["lignes"][0]
    declaration.appeler(
        "PUT",
        f"/lignes/{ligne['id']}",
        {"taux_dd": "7", "taux_tva": "19"},
        version_ligne=ligne["version"],
    )
    produit = client.get(chemin).json()["marchandises"][0]
    corps = {"designation": "Tissu", "quantite": "5", "valeur": "9", "code_ngp": "52081100"}
    client.put(f"{chemin}/marchandises/{produit['id']}?version=1", json=corps)
    declaration.appeler("POST", "/reprendre")
    assert Decimal(declaration.etat["lignes"][0]["taux_dd"]) == 7
    assert Decimal(declaration.etat["lignes"][0]["valeur"]) == 9


def fournir_pieces(client, chemin):
    dossier = {"id": chemin.split("/")[1]}
    for piece in client.get(f"{chemin}/documents").json()["pieces"]:
        if piece["obligatoire"] and not piece["fournie"]:
            octets = _pdf(piece["code"])
            assert deposer(client, dossier, {"type": piece["code"]}, octets=octets).is_success


def test_parcours_jusqu_a_la_cloture(connecter, dossier_pret):
    client = connecter()
    chemin = dossier_pret(mode="routier")
    declaration = Dossier(client, chemin)
    depot = {"numero": "C 1234", "couloir": "vert"}
    assert declaration.passer("deposee", **depot).status_code == 409
    declaration.appeler("POST", "/calculer")
    declaration.valider()
    assert declaration.passer("deposee").json()["details"][0]["champ"] == "numero"
    refus = declaration.passer("deposee", **depot).json()
    assert any("Facture commerciale" in d["message"] for d in refus["details"])
    fournir_pieces(client, chemin)
    demain = str(date.today() + timedelta(days=1))
    futur = declaration.passer("deposee", **depot, date_effet=demain)
    assert futur.json()["details"][0]["champ"] == "date_effet"
    assert declaration.passer("deposee", **depot).json()["numero"] == "C 1234"
    assert declaration.appeler("PUT", "", SAISIE).status_code == 409
    assert declaration.passer("bae").status_code == 409
    assert declaration.passer("liquidee").status_code == 200
    assert declaration.passer("bae").json()["message"].startswith("Des droits")
    for statut in ("payee", "bae", "enlevee"):
        assert declaration.passer(statut).status_code == 200

    expedition = {"mode": "routier", "arrivee_reelle": JOUR}
    client.post(f"{chemin}/expeditions", json=expedition)
    etapes = {e["code"]: e for e in client.get(f"{chemin}/etapes").json()}
    assert all(etapes[c]["faite"] for c in ("ARRIVEE", "DEPOT", "PAIEMENT", "BAE", "ENLEVEMENT"))
    dossier = client.get(chemin).json()
    assert dossier["statut"] == "en_cours"
    statut = f"{chemin}/statut?version={dossier['version']}"
    restes = client.post(statut, json={"statut": "cloture"}).json()["details"]
    assert {d["message"] for d in restes} == {
        "Étape à terminer : Titre domicilié en banque.",
        "Étape à terminer : Dossier apuré auprès de la banque.",
    }
    for code in ("DOMICILIATION", "APUREMENT"):
        assert client.put(f"{chemin}/etapes/{code}", json={"fait_le": JOUR}).status_code == 200
    assert client.post(statut, json={"statut": "cloture"}).json()["statut"] == "cloture"


def test_depot_par_derogation_trace(connecter, dossier_pret):
    client, chemin = connecter(), dossier_pret()
    declaration = Dossier(client, chemin)
    declaration.appeler("POST", "/calculer")
    declaration.valider()
    assert declaration.passer("deposee", numero="1", motif="Accord").status_code == 200
    texte = client.get(chemin).json()["evenements"][0]["texte"]
    assert "dérogation" in texte
    assert "Motif : Accord" in texte
    assert declaration.passer("litige").json()["details"][0]["champ"] == "motif"


def test_demande_d_enlevement_a_regulariser(connecter, dossier_pret):
    client, chemin = connecter(), dossier_pret()
    Dossier(client, chemin, type="dae")
    version = client.get(chemin).json()["version"]
    refus = client.post(f"{chemin}/statut?version={version}", json={"statut": "cloture"}).json()
    assert any("régulariser" in d["message"] for d in refus["details"])


def test_etapes_manuelles(connecter, dossier):
    client = connecter(Role.AGENT)
    chemin = f"dossiers/{dossier()['id']}/etapes"
    fait = client.put(f"{chemin}/DOMICILIATION", json={"fait_le": JOUR}).json()
    assert fait[0]["faite"]
    assert client.put(f"{chemin}/DOMICILIATION", json={"fait_le": JOUR}).status_code == 200
    assert not client.delete(f"{chemin}/DOMICILIATION").json()[0]["faite"]
    assert client.put(f"{chemin}/ARRIVEE", json={"fait_le": JOUR}).status_code == 409
    assert client.put(f"{chemin}/CONTROLE_TECHNIQUE", json={"fait_le": JOUR}).status_code == 404
    lecteur = connecter(Role.CONSULTATION)
    assert lecteur.put(f"{chemin}/DOMICILIATION", json={"fait_le": JOUR}).status_code == 403


def test_droits_et_agences(connecter, dossier_pret):
    chemin = dossier_pret()
    declaration = Dossier(connecter(Role.DECLARANT), chemin)
    assert connecter(Role.AGENT).post(f"{chemin}/declarations", json=SAISIE).status_code == 403
    voisin = connecter(Role.DECLARANT, "SFX")
    assert voisin.get(f"{chemin}/declarations").status_code == 404
    declaration.client = voisin
    assert declaration.appeler("POST", "/calculer").status_code == 404


def test_tarif_le_plus_precis(connecter, dossier, marchandise):
    client = connecter()
    for code, origine, taux in (
        ("52081100", None, "30"),
        ("52081100", "FR", "0"),
        ("5208110010", None, "15"),
    ):
        corps = TARIF | {"code": code, "origine": origine, "taux_dd": taux}
        assert client.post("tarif", json=corps).status_code == 201
    assert client.post("tarif", json=TARIF).json()["details"][0]["champ"] == "code"
    cree = dossier()
    for code, origine in (("52081100", "CN"), ("52081100", "FR"), ("5208110010", "FR")):
        marchandise(cree["id"], code_ngp=code, origine=origine)
    lignes = Dossier(client, f"dossiers/{cree['id']}").etat["lignes"]
    assert [Decimal(ligne["taux_dd"]) for ligne in lignes] == [30, 0, 15]


def test_import_du_tarif(connecter):
    client = connecter(Role.DECLARANT)
    client.post("tarif", json=TARIF)

    def importer(*lignes):
        octets = ecrire_classeur("Tarif", list(COLONNES), lignes)
        fichiers = {"fichier": ("t.xlsx", octets)}
        return client.post("tarif/import?simulation=false", files=fichiers).json()

    bonnes = (
        [52081100, "Tissu", None, "12,5", 0, 19, "oui", "non"],
        [1012100, "Chevaux", None, 0, 0, 7, "non", "non"],
    )
    assert importer(*bonnes)["enregistre"]
    page = client.get("tarif").json()["elements"]
    assert [(t["code"], Decimal(t["taux_dd"])) for t in page] == [
        ("01012100", Decimal(0)),
        ("52081100", Decimal("12.5")),
    ]
    refus = importer(["12", "x", None, 0, 0, 19, "non", "non"], *bonnes[:1], *bonnes[:1])
    assert [e["ligne"] for e in refus["erreurs"]] == [2, 4]
    assert connecter(Role.AGENT).get("tarif/modele").status_code == 403


def test_machine_a_etats_complete():
    s = StatutDeclaration
    atteints, a_voir = set(), [s.BROUILLON]
    while a_voir:
        statut = a_voir.pop()
        if statut not in atteints:
            atteints.add(statut)
            a_voir += statut.suivants
    assert atteints == set(s)
