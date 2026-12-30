import io

import pytest
from openpyxl import load_workbook
from sqlalchemy import text
from transivar_server.modules.tiers.service import COLONNES
from transivar_server.noyau.excel import ecrire_classeur
from transivar_shared.acces import Role

RIB = "10006035183598478831"
IBAN = "FR1420041010050500013M02606"
CLIENT = {
    "raison_sociale": "Société Médina",
    "est_client": True,
    "ville": "Béja",
    "matricule_fiscal": "1234567a/a/m/000",
    "rib": RIB,
}


def classeur(*lignes):
    return ecrire_classeur("Tiers", list(COLONNES), lignes)


def ligne(nom, matricule=None, client="oui"):
    return [nom, client, "non", "", "TN", matricule, "oui", None, None, None, 1000, "Tunis"]


def importer(client, octets, simulation=True):
    return client.post(
        "tiers/import", params={"simulation": simulation}, files={"fichier": ("t.xlsx", octets)}
    )


@pytest.mark.parametrize("role", Role)
def test_droits(connecter, role):
    client = connecter(role)
    peut = role in (Role.ADMINISTRATEUR, Role.AGENT)
    assert client.get("tiers").status_code == 200
    assert client.post("tiers", json=CLIENT).status_code == (201 if peut else 403)
    assert importer(client, b"x").status_code == (422 if peut else 403)
    assert client.get("tiers/modele").status_code == (200 if peut else 403)


def test_cycle_complet(connecter):
    client = connecter(Role.AGENT)
    cree = client.post("tiers", json=CLIENT).json()
    assert cree["matricule_fiscal"] == "1234567AAM000"
    chemin = f"tiers/{cree['id']}"
    modifie = client.put(f"{chemin}?version=1", json=CLIENT | {"ville": "Jendouba"}).json()
    assert (modifie["version"], modifie["ville"]) == (2, "Jendouba")
    assert client.put(f"{chemin}?version=1", json=CLIENT).status_code == 409
    assert client.delete(f"{chemin}?version=2").status_code == 204
    assert client.get(chemin).status_code == 404
    assert client.post("tiers", json=CLIENT).status_code == 201


@pytest.mark.parametrize("q", ["societe MEDINA", "béj", "medina beja", "1234567 A A M 000"])
def test_recherche_sans_accents(connecter, q):
    client = connecter()
    client.post("tiers", json=CLIENT)
    client.post("tiers", json={"raison_sociale": "Autre 100%", "est_fournisseur": True})
    assert [
        t["raison_sociale"] for t in client.get("tiers", params={"q": q}).json()["elements"]
    ] == ["Société Médina"]


def test_filtres_et_pagination(connecter):
    client = connecter()
    for i in range(5):
        client.post(
            "tiers", json={"raison_sociale": f"T{i}", "est_transporteur": i > 2, "est_client": True}
        )
    assert client.get("tiers", params={"genre": "transporteur"}).json()["total"] == 2
    page = client.get("tiers", params={"page": 2, "taille": 2}).json()
    assert ([t["raison_sociale"] for t in page["elements"]], page["total"]) == (["T2", "T3"], 5)
    assert client.get("tiers", params={"q": "%"}).json()["total"] == 0
    assert client.get("tiers", params={"pays": "fr"}).json()["total"] == 0


@pytest.mark.parametrize(
    "changement",
    [
        {"est_client": False},
        {"matricule_fiscal": "123"},
        {"rib": RIB[:-1] + "2"},
        {"rib": "FR1420041010050500013M02607"},
        {"pays": "Tunisie"},
        {"inconnu": 1},
        {"raison_sociale": "  "},
        {"raison_sociale": "a\x00b"},
    ],
)
def test_saisies_refusees(connecter, changement):
    reponse = connecter().post("tiers", json=CLIENT | changement)
    assert reponse.json()["code"] == "validation"


def test_coordonnees_bancaires_protegees(connecter, moteur):
    admin = connecter()
    id_ = admin.post("tiers", json=CLIENT).json()["id"]
    assert connecter(Role.COMPTABLE).get(f"tiers/{id_}").json()["rib"] == RIB
    assert connecter(Role.CONSULTATION).get(f"tiers/{id_}").json()["rib"] == "•••• 8831"
    with moteur.connect() as connexion:
        brut = str(connexion.execute(text("SELECT * FROM tiers")).all())
        journal = str(connexion.execute(text("SELECT * FROM audit")).all())
    for secret in (RIB, "1234567AAM000"):
        assert secret not in brut
        assert secret not in journal
    etranger = CLIENT | {"pays": "FR", "matricule_fiscal": "FR 12", "rib": IBAN}
    assert admin.post("tiers", json=etranger).status_code == 201


def test_matricule_unique(connecter):
    client = connecter()
    client.post("tiers", json=CLIENT)
    double = client.post("tiers", json=CLIENT | {"matricule_fiscal": "1234567 AAM 000"})
    assert double.json()["details"][0]["champ"] == "matricule_fiscal"


def test_import_simule_puis_enregistre(connecter):
    client = connecter()
    octets = classeur(ligne("Alpha", "1111111A"), ligne("Bêta"), [None] * 14)
    simulation = importer(client, octets).json()
    assert simulation == {"lignes": 2, "erreurs": [], "enregistre": False}
    assert client.get("tiers").json()["total"] == 0
    assert importer(client, octets, simulation=False).json()["enregistre"]
    alpha = client.get("tiers", params={"q": "alpha"}).json()["elements"][0]
    assert alpha["code_postal"] == "1000"


def test_import_tout_ou_rien(connecter):
    client = connecter()
    octets = classeur(
        ligne("Bonne", "1111111A"), ligne("Double", "1111111A"), ligne("Sans rôle", client="non")
    )
    resultat = importer(client, octets, simulation=False).json()
    assert [e["ligne"] for e in resultat["erreurs"]] == [3, 4]
    assert not resultat["enregistre"]
    assert client.get("tiers").json()["total"] == 0


def test_fichiers_illisibles(connecter):
    client = connecter()
    for octets in (b"pas un classeur", b"", ecrire_classeur("T", ["Nom"], [["x"]])):
        assert importer(client, octets).status_code == 422


def test_modele_importable_et_texte_non_interprete(connecter):
    client = connecter()
    octets = client.get("tiers/modele").content
    assert importer(client, octets).json()["erreurs"] == []
    piege = load_workbook(io.BytesIO(ecrire_classeur("T", ["A"], [["=1+1"]])))
    assert piege.active["A2"].data_type == "s"
