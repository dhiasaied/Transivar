import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from conftest import MOT_DE_PASSE
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from transivar_server.modules.acces.modeles import SessionUtilisateur, Utilisateur
from transivar_server.noyau.modeles import maintenant
from transivar_server.noyau.securite import code_totp
from transivar_shared.acces import Role

NOUVEAU = "phrase secrète différente"


def demander(client, email="agent.tun@test.tn", mot_de_passe=MOT_DE_PASSE, **suite):
    return client.post("connexion", json={"email": email, "mot_de_passe": mot_de_passe, **suite})


def saisie(existantes, **suite):
    return {
        "nom": "Nouvel Agent",
        "email": "nouveau@test.tn",
        "role": "agent",
        "agences": [str(existantes["TUN"])],
    } | suite


# Pour chaque route : méthode, chemin, rôles acceptés.
TOUS = set(Role)
ADMIN = {Role.ADMINISTRATEUR}
DROITS = [
    ("GET", "compte", TOUS),
    ("GET", "agences", TOUS),
    ("POST", "agences", ADMIN),
    ("GET", "utilisateurs", ADMIN),
    ("POST", "utilisateurs", ADMIN),
    ("GET", "audit", ADMIN),
    ("GET", "audit/verification", ADMIN),
]


@pytest.mark.parametrize("role", Role)
def test_droits_de_chaque_role(connecter, role):
    client = connecter(role)
    for methode, chemin, acceptes in DROITS:
        statut = client.request(methode, chemin, json={} if methode == "POST" else None).status_code
        assert (statut != 403) == (role in acceptes), (methode, chemin)
        assert statut != 401


def test_sans_jeton_ou_jeton_faux(client):
    for _, chemin, _ in DROITS:
        assert client.get(f"/api/v1/{chemin}").status_code in (401, 405)
    reponse = client.get("/api/v1/compte", headers={"Authorization": "Bearer faux"})
    assert reponse.json()["code"] == "non_authentifie"


def test_meme_refus_pour_compte_inconnu(connecter):
    client = connecter(Role.AGENT)
    faux = demander(client, mot_de_passe="faux").json()
    inconnu = demander(client, email="inconnu@test.tn").json()
    assert faux["message"] == inconnu["message"]


def test_blocage_apres_plusieurs_echecs(connecter, moteur):
    client = connecter(Role.AGENT)
    for _ in range(5):
        assert demander(client, mot_de_passe="faux").status_code == 401
    assert demander(client).status_code == 401
    with Session(moteur) as session:
        session.execute(update(Utilisateur).values(bloque_jusqua=maintenant()))
        session.commit()
    assert demander(client).status_code == 200


def test_echecs_simultanes_tous_comptes(connecter, moteur):
    client = connecter(Role.AGENT)
    with ThreadPoolExecutor(4) as bassin:
        list(bassin.map(lambda _: demander(client, mot_de_passe="faux"), range(4)))
    with Session(moteur) as session:
        assert session.scalar(select(Utilisateur.echecs)) == 4


def test_renouvellement_a_usage_unique(connecter):
    client = connecter(Role.AGENT)
    premier = {"renouvellement": client.jetons["renouvellement"]}
    jetons = client.post("connexion/renouveler", json=premier).json()
    assert client.get("compte").status_code == 401
    client.headers["Authorization"] = f"Bearer {jetons['acces']}"
    assert client.get("compte").status_code == 200
    # Réutiliser l'ancien jeton ferme la session entière.
    assert client.post("connexion/renouveler", json=premier).status_code == 401
    assert client.get("compte").status_code == 401


@pytest.mark.parametrize("champ", ["acces_expire_le", "expire_le"])
def test_expiration(connecter, moteur, champ):
    client = connecter(Role.AGENT)
    with Session(moteur) as session:
        passe = maintenant() - timedelta(seconds=1)
        session.execute(update(SessionUtilisateur).values({champ: passe}))
        session.commit()
    if champ == "acces_expire_le":
        assert client.get("compte").status_code == 401
    else:
        corps = {"renouvellement": client.jetons["renouvellement"]}
        assert client.post("connexion/renouveler", json=corps).status_code == 401


def test_deconnexion(connecter):
    client = connecter(Role.AGENT)
    assert client.post("connexion/fermer").status_code == 204
    assert client.get("compte").status_code == 401


def test_cycle_d_un_nouveau_compte(connecter, agences):
    admin = connecter()
    cree = admin.post("utilisateurs", json=saisie(agences))
    assert cree.status_code == 201
    provisoire = cree.json()["mot_de_passe"]

    nouveau = connecter(Role.CONSULTATION)
    jetons = demander(nouveau, "nouveau@test.tn", provisoire).json()
    nouveau.headers["Authorization"] = f"Bearer {jetons['acces']}"
    assert nouveau.get("agences").json()["code"] == "mot_de_passe_a_changer"
    trop_court = {"actuel": provisoire, "nouveau": "court"}
    assert nouveau.post("compte/mot-de-passe", json=trop_court).status_code == 422
    change = {"actuel": provisoire, "nouveau": NOUVEAU}
    assert nouveau.post("compte/mot-de-passe", json=change).status_code == 200
    assert [a["code"] for a in nouveau.get("agences").json()] == ["TUN"]
    assert demander(nouveau, "nouveau@test.tn", provisoire).status_code == 401

    # Désactivation : effet immédiat.
    utilisateur = cree.json()["utilisateur"]
    version = next(
        u["version"]
        for u in admin.get("utilisateurs").json()["elements"]
        if u["id"] == utilisateur["id"]
    )
    corps = saisie(agences, actif=False)
    assert (
        admin.put(f"utilisateurs/{utilisateur['id']}?version={version}", json=corps).status_code
        == 200
    )
    assert nouveau.get("compte").status_code == 401


def test_saisies_refusees(connecter, agences):
    admin = connecter()
    assert admin.post("utilisateurs", json=saisie(agences, agences=[])).status_code == 422
    inconnue = saisie(agences, agences=[str(uuid4())])
    assert admin.post("utilisateurs", json=inconnue).status_code == 422
    assert admin.post("utilisateurs", json=saisie(agences)).status_code == 201
    double = admin.post("utilisateurs", json=saisie(agences, email="NOUVEAU@test.tn"))
    assert (double.status_code, double.json()["details"][0]["champ"]) == (409, "email")


def test_dernier_administrateur_protege(connecter):
    admin = connecter()
    moi = admin.get("utilisateurs").json()["elements"][0]
    corps = {"nom": moi["nom"], "email": moi["email"], "role": "administrateur", "actif": False}
    reponse = admin.put(f"utilisateurs/{moi['id']}?version={moi['version']}", json=corps)
    assert reponse.json()["code"] == "regle_metier"
    assert admin.get("compte").status_code == 200


def test_double_authentification(connecter):
    client = connecter(Role.AGENT)
    secret = client.post("compte/double-authentification").json()["secret"]
    assert demander(client).status_code == 200  # inactive tant qu'elle n'est pas confirmée
    pas = int(time.time()) // 30
    faux = client.post("compte/double-authentification/confirmer", json={"code": "abc"})
    assert faux.status_code == 422
    code = {"code": code_totp(secret, pas)}
    assert client.post("compte/double-authentification/confirmer", json=code).status_code == 200
    assert demander(client).json()["code"] == "code_requis"
    assert demander(client, **code).status_code == 401  # déjà utilisé
    assert demander(client, code=code_totp(secret, pas + 1)).status_code == 200
    corps = {"mot_de_passe": MOT_DE_PASSE}
    assert client.post("compte/double-authentification/desactiver", json=corps).status_code == 200
    assert demander(client).status_code == 200


def test_code_totp_conforme_rfc_6238():
    # Vecteur officiel : secret « 12345678901234567890 », instant 59 s.
    assert code_totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 1) == "287082"


def test_secrets_absents_de_la_base_et_de_l_audit(connecter, moteur):
    client = connecter(Role.AGENT)
    secret = client.post("compte/double-authentification").json()["secret"]
    with moteur.connect() as connexion:
        brut = connexion.execute(text("SELECT totp_secret, mot_de_passe FROM utilisateur")).one()
        journal = str(connexion.execute(text("SELECT * FROM audit")).all())
    assert secret.encode() not in bytes(brut[0])
    assert MOT_DE_PASSE not in brut[1]
    assert brut[1] not in journal
    assert secret not in journal


def test_agences(connecter, agences):
    admin = connecter()
    corps = {"code": "bze", "nom": "Bizerte", "ville": "Bizerte"}
    creee = admin.post("agences", json=corps).json()
    assert creee["code"] == "BZE"
    chemin = f"agences/{creee['id']}"
    assert admin.post("agences", json=corps).json()["code"] == "deja_utilise"
    assert admin.put(f"{chemin}?version=1", json=corps | {"nom": "Nord"}).json()["version"] == 2
    assert admin.put(f"{chemin}?version=1", json=corps).json()["code"] == "conflit_version"
    assert admin.delete(f"{chemin}?version=2").status_code == 204
    assert admin.delete(f"{chemin}?version=3").status_code == 404
    connecter(Role.AGENT)
    assert admin.delete(f"agences/{agences['TUN']}?version=1").status_code == 409


def test_audit_avant_apres_et_integrite(connecter, agences, moteur, proprietaire):
    admin = connecter()
    admin.headers["X-Poste"] = "PC-TEST"
    corps = {"code": "TUN", "nom": "Siège", "ville": "TUN"}
    admin.put(f"agences/{agences['TUN']}?version=1", json=corps)
    ligne = admin.get("audit", params={"action": "modification"}).json()["elements"]
    ligne = next(e for e in ligne if e["objet_type"] == "agence")
    assert (ligne["avant"], ligne["apres"]) == ({"nom": "TUN"}, {"nom": "Siège"})
    assert (ligne["poste"], ligne["auteur"]) == ("PC-TEST", "administrateur.tun@test.tn")
    assert admin.get("audit/verification").json()["integre"]

    for requete in ("UPDATE audit SET auteur = 'x'", "DELETE FROM audit"):
        for moteur_teste in (moteur, proprietaire):
            with pytest.raises(DBAPIError), moteur_teste.begin() as connexion:
                connexion.execute(text(requete))
    # Même en contournant la protection, l'altération se voit.
    with proprietaire.begin() as connexion:
        connexion.execute(text("ALTER TABLE audit DISABLE TRIGGER audit_ajout_seul"))
        connexion.execute(
            text("UPDATE audit SET auteur = 'autre' WHERE id = :i"), {"i": ligne["id"]}
        )
        connexion.execute(text("ALTER TABLE audit ENABLE TRIGGER audit_ajout_seul"))
    verification = admin.get("audit/verification").json()
    assert (verification["integre"], verification["premiere_anomalie"]) == (False, ligne["id"])


def test_audit_simultane_reste_enchaine(connecter):
    admin = connecter()

    def creer(n):
        corps = {"code": f"A{n}", "nom": "x", "ville": "x"}
        return admin.post("agences", json=corps).status_code

    with ThreadPoolExecutor(6) as bassin:
        assert set(bassin.map(creer, range(10, 22))) == {201}
    assert admin.get("audit/verification").json()["integre"]
