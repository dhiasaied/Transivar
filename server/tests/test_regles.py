from decimal import Decimal

import pytest
from pydantic import ValidationError
from transivar_shared.acces import Role
from transivar_shared.formules import FormuleInvalide, evaluer, evaluer_nombre
from transivar_shared.regles import ContenuRegles, Exigence

DEBUT = "2026-06-01"


@pytest.mark.parametrize(
    ("formule", "attendu"),
    [
        ("VD * 0.1", "10.0"),
        ("max(VD / 4, 30, 2)", "30"),
        ("-(VD - 1)", "-99"),
        ("0.1 + 0.2", "0.3"),
    ],
)
def test_formules_exactes(formule, attendu):
    assert evaluer_nombre(formule, {"VD": Decimal(100)}) == Decimal(attendu)


@pytest.mark.parametrize(
    "formule",
    [
        "__import__('os')",
        "VD.real",
        "VD ** 999999",
        "[VD]",
        "(lambda: VD)()",
        "'a' * 9",
        "max(VD)",
        "inconnu",
        "VD / 0",
        "VD +",
        "oui + 1",
        "VD and oui",
        "True",
        "(" * 200 + "1" + ")" * 200,
        "1" * 301,
        "VD if oui else 1",
    ],
)
def test_formules_refusees(formule):
    with pytest.raises(FormuleInvalide):
        evaluer(formule, {"VD": Decimal(1), "oui": True})


@pytest.mark.parametrize(
    "taxes",
    [
        [{"code": "TVA", "libelle": "TVA", "formule": "DD * 2"}],
        [{"code": "VD", "libelle": "x", "formule": "1"}],
        [{"code": "TVA", "libelle": "TVA", "formule": "VD > 1"}],
        [{"code": "TVA", "libelle": "TVA", "formule": "VD"}] * 2,
    ],
)
def test_contenu_incoherent_refuse(taxes):
    with pytest.raises(ValidationError):
        ContenuRegles(taxes=taxes)


def test_exigence_par_code_demande_des_codes():
    with pytest.raises(ValidationError):
        Exigence(code="ABC", libelle="x", condition="codes_ngp")


def test_nouvelle_version_publiee(connecter, dossier):
    admin = connecter()
    depart = admin.get("regles/applicables").json()
    assert (depart["pays"], depart["numero"]) == ("TN", 1)
    figee = admin.put(
        f"regles/{depart['id']}?version=1",
        json={"libelle": "x", "debut": DEBUT, "contenu": depart["contenu"]},
    )
    assert figee.json()["code"] == "regle_metier"

    brouillon = admin.post(
        f"regles/{depart['id']}/dupliquer", json={"libelle": "Révision", "debut": DEBUT}
    ).json()
    chemin = f"regles/{brouillon['id']}"
    contenu = brouillon["contenu"]
    contenu["exigences"] = [{"code": "PIECE_UNIQUE", "libelle": "Pièce unique"}]
    # Un délai qui cite une pièce retirée est refusé.
    corps = {"libelle": "Révision", "debut": DEBUT, "contenu": contenu}
    assert admin.put(f"{chemin}?version=1", json=corps).status_code == 422
    contenu["delais"] = []
    corps = {"libelle": "Révision", "debut": DEBUT, "contenu": contenu}
    assert admin.put(f"{chemin}?version=1", json=corps).status_code == 200
    assert admin.get("regles/applicables").json()["numero"] == 1

    assert connecter(Role.AGENT).post(f"{chemin}/publier?version=2").status_code == 403
    assert admin.post(f"{chemin}/publier?version=2").json()["publie_le"]
    assert admin.get("regles/applicables").json()["numero"] == 2
    pieces = admin.get(f"dossiers/{dossier()['id']}/documents").json()["pieces"]
    assert [p["code"] for p in pieces] == ["PIECE_UNIQUE"]
    assert admin.delete(f"{chemin}?version=3").json()["code"] == "regle_metier"


def test_version_anterieure_non_publiable(connecter):
    admin = connecter()
    depart = admin.get("regles/applicables").json()
    ancien = admin.post(
        f"regles/{depart['id']}/dupliquer", json={"libelle": "x", "debut": "2020-01-01"}
    ).json()
    refus = admin.post(f"regles/{ancien['id']}/publier?version=1")
    assert refus.json()["details"][0]["champ"] == "debut"
