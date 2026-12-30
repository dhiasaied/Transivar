from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from pydantic import ValidationError
from transivar_shared.acces import Role
from transivar_shared.dossiers import ConteneurSaisie, MarchandiseSaisie, StatutDossier

NUMERO = "CSQU3054383"
CONTENEUR = {"numero": NUMERO, "type": "40HC"}


def saisie(dossier, **valeurs):
    return {
        "agence_id": dossier["agence_id"],
        "sens": dossier["sens"],
        "mode": dossier["mode"],
        "client_id": dossier["client"]["id"],
    } | valeurs


def test_numerotation_par_agence_et_sens(dossier, agences):
    numeros = [
        dossier()["numero"],
        dossier()["numero"],
        dossier(sens="export")["numero"],
        dossier(agence_id=str(agences["SFX"]))["numero"],
    ]
    assert [(n[:7], n[-5:]) for n in numeros] == [
        ("TUN-IMP", "00001"),
        ("TUN-IMP", "00002"),
        ("TUN-EXP", "00001"),
        ("SFX-IMP", "00001"),
    ]


def test_creations_simultanees_sans_doublon(connecter, dossier):
    modele = saisie(dossier())
    client = connecter()
    with ThreadPoolExecutor(6) as bassin:
        numeros = list(
            bassin.map(lambda _: client.post("dossiers", json=modele).json()["numero"], range(12))
        )
    assert sorted(n[-5:] for n in numeros) == [f"{i:05d}" for i in range(2, 14)]


def test_dossier_invisible_hors_agence(connecter, dossier, agences):
    chemin = f"dossiers/{dossier()['id']}"
    voisin = connecter(Role.AGENT, "SFX")
    assert voisin.get(chemin).status_code == 404
    assert voisin.get("dossiers").json()["total"] == 0
    assert voisin.post(f"{chemin}/notes", json={"texte": "x"}).status_code == 404
    assert voisin.post(f"{chemin}/conteneurs", json=CONTENEUR).status_code == 404
    demande = {"statut": "annule", "motif": "x"}
    assert voisin.post(f"{chemin}/statut?version=1", json=demande).status_code == 404
    modele = saisie(connecter(Role.AGENT).get(chemin).json())
    assert voisin.post("dossiers", json=modele).json()["details"][0]["champ"] == "agence_id"


def test_droits_par_role(connecter, dossier, marchandise):
    cree = dossier()
    chemin = f"dossiers/{cree['id']}"
    ligne = {"designation": "A", "quantite": "1", "valeur": "1"}
    attendus = {
        Role.AGENT: (201, 201),
        Role.DECLARANT: (403, 201),
        Role.COMPTABLE: (403, 403),
        Role.CONSULTATION: (403, 403),
    }
    for role, (creation, ajout) in attendus.items():
        client = connecter(role)
        assert client.get(chemin).status_code == 200
        assert client.post("dossiers", json=saisie(cree)).status_code == creation
        assert client.post(f"{chemin}/marchandises", json=ligne).status_code == ajout


def test_modification_et_conflit(connecter, dossier, agences):
    cree = dossier()
    client = connecter()
    chemin = f"dossiers/{cree['id']}?version=1"
    modifie = client.put(chemin, json=saisie(cree, incoterm="FOB", mode="routier")).json()
    assert (modifie["incoterm"], modifie["version"]) == ("FOB", 2)
    assert client.put(chemin, json=saisie(cree)).json()["code"] == "conflit_version"
    chemin = f"dossiers/{cree['id']}?version=2"
    ailleurs = saisie(cree, agence_id=str(agences["SFX"]))
    assert client.put(chemin, json=ailleurs).json()["code"] == "regle_metier"


def test_tiers_controle_et_protege(connecter, dossier):
    client = connecter()
    cree = dossier()
    fournisseur = client.post("tiers", json={"raison_sociale": "F", "est_fournisseur": True}).json()
    for client_id in (fournisseur["id"], str(uuid4())):
        refuse = client.post("dossiers", json=saisie(cree, client_id=client_id))
        assert refuse.json()["details"][0]["champ"] == "client_id"
    utilise = client.delete(f"tiers/{cree['client']['id']}?version=1")
    assert utilise.json()["code"] == "regle_metier"
    agence = client.delete(f"agences/{cree['agence_id']}?version=1")
    assert agence.json()["code"] == "regle_metier"


def test_statuts(connecter, dossier):
    client = connecter()
    chemin = f"dossiers/{dossier()['id']}"

    def passer(statut, version, motif=None):
        return client.post(
            f"{chemin}/statut?version={version}", json={"statut": statut, "motif": motif}
        )

    assert passer("annule", 1).json()["details"][0]["champ"] == "motif"
    assert passer("annule", 1, "Commande retirée").json()["statut"] == "annule"
    assert client.post(f"{chemin}/conteneurs", json=CONTENEUR).json()["code"] == "regle_metier"
    assert client.post(f"{chemin}/notes", json={"texte": "x"}).status_code == 409
    assert passer("cloture", 2, "x").status_code == 409
    rouvert = passer("en_cours", 2, "Erreur").json()
    assert "Motif : Erreur" in rouvert["evenements"][0]["texte"]
    assert {s for s in StatutDossier if not s.suivants} == set()


def test_contenu_du_dossier(connecter, dossier, marchandise):
    client = connecter()
    cree = dossier()
    chemin = f"dossiers/{cree['id']}"
    expedition = client.post(
        f"{chemin}/expeditions",
        json={"mode": "maritime", "transporteur_id": cree["client"]["id"], "titre": "bl-1"},
    ).json()
    assert expedition["titre"] == "BL-1"
    conteneur = client.post(
        f"{chemin}/conteneurs", json=CONTENEUR | {"expedition_id": expedition["id"]}
    ).json()
    ligne = marchandise(cree["id"], conteneurs=[conteneur["id"]])
    detail = client.get(chemin).json()
    assert detail["marchandises"][0]["conteneurs"] == [conteneur["id"]]
    assert detail["expeditions"][0]["transporteur"]["raison_sociale"] == "Client test"

    double = client.post(f"{chemin}/conteneurs", json=CONTENEUR)
    assert double.json()["details"][0]["champ"] == "numero"
    expedition_utilisee = client.delete(f"{chemin}/expeditions/{expedition['id']}?version=1")
    assert expedition_utilisee.status_code == 409

    assert client.delete(f"{chemin}/conteneurs/{conteneur['id']}?version=1").status_code == 204
    detail = client.get(chemin).json()
    assert detail["conteneurs"] == []
    assert detail["marchandises"][0]["conteneurs"] == []
    version = detail["marchandises"][0]["version"]
    corps = {"designation": "Tissu 2", "quantite": "2", "valeur": "3"}
    modifie = client.put(f"{chemin}/marchandises/{ligne['id']}?version={version}", json=corps)
    assert modifie.json()["designation"] == "Tissu 2"
    assert client.post(f"{chemin}/conteneurs", json=CONTENEUR).status_code == 201


def test_elements_d_un_autre_dossier_refuses(connecter, dossier, marchandise):
    client = connecter()
    un, deux = dossier(), dossier()
    ligne = marchandise(un["id"])
    chemin = f"dossiers/{deux['id']}/marchandises"
    assert client.delete(f"{chemin}/{ligne['id']}?version=1").status_code == 404
    conteneur = client.post(f"dossiers/{un['id']}/conteneurs", json=CONTENEUR).json()
    corps = {"designation": "A", "quantite": "1", "valeur": "1", "conteneurs": [conteneur["id"]]}
    assert client.post(chemin, json=corps).json()["details"][0]["champ"] == "conteneurs"


def test_pas_de_conteneur_en_aerien(connecter, dossier):
    aerien = dossier(mode="aerien")
    reponse = connecter().post(f"dossiers/{aerien['id']}/conteneurs", json=CONTENEUR)
    assert reponse.json()["code"] == "regle_metier"


@pytest.mark.parametrize("q", ["00001", "cmd 7", "CLIENT", "csqu 305", "bl-9"])
def test_recherche(connecter, dossier, q):
    client = connecter()
    cree = dossier(reference_client="CMD-7")
    chemin = f"dossiers/{cree['id']}"
    client.post(f"{chemin}/conteneurs", json=CONTENEUR)
    client.post(f"{chemin}/expeditions", json={"mode": "maritime", "titre": "BL-99"})
    assert client.get("dossiers", params={"q": q}).json()["total"] == 1
    assert client.get("dossiers", params={"q": "absent"}).json()["total"] == 0
    assert client.get("dossiers", params={"q": q, "sens": "export"}).json()["total"] == 0


@pytest.mark.parametrize("numero", [NUMERO, "csqu 305438/3", "MSCU6639870"])
def test_numeros_iso_acceptes(numero):
    assert len(ConteneurSaisie(numero=numero, type="40HC").numero) == 11


@pytest.mark.parametrize("numero", ["CSQU3054384", "CSQX3054383", "CSQU305438"])
def test_numeros_iso_refuses(numero):
    with pytest.raises(ValidationError):
        ConteneurSaisie(numero=numero, type="40HC")


@pytest.mark.parametrize(
    "changement",
    [{"code_ngp": "123"}, {"poids_brut": 1, "poids_net": 2}, {"quantite": 0}, {"valeur": -1}],
)
def test_marchandises_refusees(changement):
    base = {"designation": "A", "quantite": 1, "valeur": 1}
    with pytest.raises(ValidationError):
        MarchandiseSaisie(**(base | changement))
