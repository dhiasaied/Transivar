import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from transivar_server.config import lire_configuration
from transivar_server.modules.documents.demo import _pdf
from transivar_server.modules.documents.stockage import nettoyer_nom
from transivar_server.noyau.excel import ecrire_classeur
from transivar_shared.acces import Role

PDF = _pdf("Facture")
FACTURE = {"type": "FACTURE_COMMERCIALE"}


def deposer(client, dossier, donnees=FACTURE, nom="facture.pdf", octets=PDF):
    return client.post(
        f"dossiers/{dossier['id']}/documents",
        files={"fichier": (nom, octets)},
        data={"donnees": json.dumps(donnees)},
    )


def fichiers():
    return {f for f in Path(lire_configuration().documents_dossier).rglob("*") if f.is_file()}


def codes(client, dossier, **filtre):
    pieces = client.get(f"dossiers/{dossier['id']}/documents").json()["pieces"]
    return {p["code"] for p in pieces if all(p[c] == v for c, v in filtre.items())}


def test_pieces_selon_le_dossier(connecter, dossier, marchandise):
    client = connecter()
    mer = dossier()
    assert "CONNAISSEMENT" in codes(client, mer)
    assert not codes(client, mer) & {
        "LTA",
        "AMC",
        "FACTURE_DEFINITIVE",
        "CERTIFICAT_PHYTOSANITAIRE",
    }
    marchandise(mer["id"], code_ngp="08051000", controle_technique=True, dangereuse=True)
    assert {"AMC", "CERTIFICAT_PHYTOSANITAIRE", "FICHE_SECURITE"} <= codes(client, mer)
    export = codes(client, dossier(sens="export", mode="aerien"))
    assert {"LTA", "FACTURE_DEFINITIVE"} <= export
    assert "TITRE_DOMICILIE" not in export


def test_depot_versions_et_telechargement(connecter, dossier, moteur):
    client = connecter()
    cree = dossier()
    document = deposer(client, cree, FACTURE | {"reference": "F-1"}, "Facture été.pdf").json()
    assert document["libelle"] == "Facture commerciale"
    assert "FACTURE_COMMERCIALE" in codes(client, cree, fournie=True)
    chemin = f"dossiers/{cree['id']}/documents/{document['id']}"
    double = client.post(f"{chemin}/versions", files={"fichier": ("a.pdf", PDF)})
    assert double.json()["details"][0]["champ"] == "fichier"
    seconde = client.post(f"{chemin}/versions", files={"fichier": ("b.pdf", _pdf("v2"))}).json()
    assert [v["numero"] for v in seconde["versions"]] == [2, 1]

    lecture = connecter(Role.CONSULTATION).get(f"{chemin}/versions/1")
    assert lecture.content == PDF
    assert "attachment" in lecture.headers["content-disposition"]
    assert client.get(f"{chemin}/versions/9").status_code == 404
    audit = client.get("audit", params={"action": "telechargement"}).json()
    assert audit["elements"][0]["objet_id"] == document["id"]
    assert all(b"%PDF" not in f.read_bytes() for f in fichiers())

    assert client.delete(f"{chemin}?version={seconde['version']}").status_code == 204
    assert "FACTURE_COMMERCIALE" in codes(client, cree, fournie=False)
    assert deposer(client, cree).status_code == 201


def test_piece_expiree(connecter, dossier):
    client = connecter()
    cree = dossier()
    hier = str(date.today() - timedelta(days=1))
    deposer(client, cree, {"type": "TITRE_DOMICILIE", "expire_le": hier})
    assert codes(client, cree, expiree=True) == {"TITRE_DOMICILIE"}


@pytest.mark.parametrize(
    ("nom", "octets", "donnees", "champ"),
    [
        ("a.pdf", b"MZ programme", FACTURE, "fichier"),
        ("a.exe", PDF, FACTURE, "fichier"),
        ("a.png", PDF, FACTURE, "fichier"),
        ("a.pdf", b"", FACTURE, "fichier"),
        ("a.pdf", PDF, {"type": "INCONNU"}, "type"),
        ("a.pdf", PDF, {"type": "AUTRE"}, "libelle"),
        ("a.pdf", PDF, {}, "type"),
    ],
)
def test_depots_refuses(connecter, dossier, nom, octets, donnees, champ):
    avant = fichiers()
    reponse = deposer(connecter(), dossier(), donnees, nom, octets)
    assert reponse.status_code == 422
    assert reponse.json()["details"][0]["champ"] == champ
    assert fichiers() == avant


def test_classeur_accepte_et_taille_limitee(connecter, dossier):
    client, cree = connecter(), dossier()
    classeur = ecrire_classeur("Colis", ["A"], [["1"]])
    assert deposer(client, cree, {"type": "LISTE_COLISAGE"}, "l.xlsx", classeur).status_code == 201
    trop = PDF + b"0" * 25 * 1024 * 1024
    assert "25 Mo" in deposer(client, cree, octets=trop).json()["message"]


def test_droits_et_agences(connecter, dossier):
    cree = dossier()
    document = deposer(connecter(Role.DECLARANT), cree).json()
    assert deposer(connecter(Role.COMPTABLE), cree).status_code == 403
    voisin = connecter(Role.AGENT, "SFX")
    chemin = f"dossiers/{cree['id']}/documents"
    assert voisin.get(chemin).status_code == 404
    assert voisin.get(f"{chemin}/{document['id']}/versions/1").status_code == 404
    autre = dossier()
    ailleurs = f"dossiers/{autre['id']}/documents/{document['id']}/versions/1"
    assert connecter().get(ailleurs).status_code == 404


def test_cloture_bloquee_puis_derogation(connecter, dossier):
    client = connecter()
    chemin = f"dossiers/{dossier()['id']}/statut?version=1"
    refus = client.post(chemin, json={"statut": "cloture"}).json()
    assert "Pièce manquante : Facture commerciale." in [d["message"] for d in refus["details"]]
    accepte = client.post(chemin, json={"statut": "cloture", "motif": "Accord du chef"}).json()
    assert accepte["statut"] == "cloture"
    assert "dérogation" in accepte["evenements"][0]["texte"]


@pytest.mark.parametrize(
    ("nom", "attendu"),
    [("../../a.pdf", "a.pdf"), ("C:\\x\\b?.pdf", "b.pdf"), (None, "document"), ("...", "document")],
)
def test_noms_de_fichiers(nom, attendu):
    assert nettoyer_nom(nom) == attendu


def test_fichier_retire_si_l_enregistrement_echoue(connecter, dossier, monkeypatch):
    client, cree = connecter(), dossier()
    avant = fichiers()

    def echouer(*_):
        raise RuntimeError("panne")

    monkeypatch.setattr("transivar_server.modules.documents.service.ajouter_evenement", echouer)
    assert deposer(client, cree).status_code == 500
    assert fichiers() == avant
