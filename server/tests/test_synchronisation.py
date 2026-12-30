"""Changements envoyés aux postes, puis fusion et conflits des saisies faites sans connexion."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session
from test_declarations import Dossier as Poste
from test_declarations import dossier_pret  # noqa: F401
from test_documents import deposer
from transivar_server.config import lire_configuration
from transivar_server.modules.acces.autorisation import Acteur
from transivar_server.modules.acces.modeles import Utilisateur
from transivar_server.modules.documents.demo import _pdf
from transivar_server.modules.synchronisation.descente import changements
from transivar_shared.acces import Role

EXPEDITION = {"mode": "maritime", "titre": "BL1"}


def recevoir(client, precedent=None, **valeurs):
    p = precedent or {"repere": 0, "perimetre": ""}
    parametres = {"depuis": p["repere"], "perimetre": p["perimetre"]} | valeurs
    reponse = client.get("synchronisation/changements", params=parametres)
    assert reponse.status_code == 200, reponse.text
    return reponse.json()


def envoyer(client, fichier=None, **valeurs):
    base = {"cle": str(uuid4()), "id": str(uuid4()), "fait_le": str(datetime.now(UTC))}
    return client.post(
        "synchronisation/operations",
        data={"operation": json.dumps(base | valeurs)},
        files={"fichier": fichier} if fichier else None,
    )


def modifier(client, objet, entite, base, valeurs, **autres):
    return envoyer(
        client,
        objet=objet,
        action="modifier",
        id=entite["id"],
        version=entite["version"],
        base=base,
        valeurs=valeurs,
        **autres,
    )


def actions(client):
    return [a["action"] for a in client.get("audit").json()["elements"]]


# Changements


def test_premiere_copie_puis_seulement_les_nouveautes(connecter, dossier):
    client = connecter(Role.AGENT)
    cree = dossier()
    copie = recevoir(client)
    assert copie["repartir"]
    assert not copie["reste"]
    assert copie["jours"] == 7
    assert [p["dossier"]["numero"] for p in copie["dossiers"]] == [cree["numero"]]
    paquet = copie["dossiers"][0]
    assert paquet["documents"]["pieces"]
    assert paquet["etapes"]
    assert [t["raison_sociale"] for t in copie["tiers"]] == ["Client test"]
    assert [a["code"] for a in copie["agences"]] == ["TUN"]
    assert copie["regles"]

    suite = recevoir(client, copie)
    assert not suite["repartir"]
    assert suite["dossiers"] == suite["tiers"] == suite["agences"] == []


@pytest.mark.parametrize("genre", ["marchandise", "note", "document", "declaration", "suppression"])
def test_tout_changement_du_dossier_est_signale(connecter, dossier_pret, genre):  # noqa: F811
    client = connecter()
    chemin = dossier_pret()
    declaration = Poste(client, chemin)
    copie = recevoir(client)
    dossier = client.get(chemin).json()
    if genre == "marchandise":
        client.post(f"{chemin}/marchandises", json={"designation": "a", "quantite": 1, "valeur": 1})
    elif genre == "note":
        client.post(f"{chemin}/notes", json={"texte": "Appelé"})
    elif genre == "document":
        assert deposer(client, dossier, octets=_pdf("a")).status_code == 201
    elif genre == "declaration":
        assert declaration.appeler("POST", "/calculer").status_code == 200
    else:
        m = dossier["marchandises"][0]
        reponse = client.delete(
            f"{chemin}/marchandises/{m['id']}", params={"version": m["version"]}
        )
        assert reponse.status_code == 204
    recu = recevoir(client, copie)
    assert [p["dossier"]["id"] for p in recu["dossiers"]] == [dossier["id"]]
    assert recu["dossiers"][0]["dossier"] == client.get(chemin).json()


def test_seules_les_agences_autorisees(connecter, dossier):
    dossier()
    ailleurs = recevoir(connecter(Role.AGENT, "SFX"))
    assert ailleurs["dossiers"] == []
    assert len(ailleurs["tiers"]) == 1


def test_changement_de_droits_refait_la_copie(connecter, dossier, moteur, agences):
    dossier()
    client = connecter(Role.AGENT, "SFX")
    copie = recevoir(client)
    admin = connecter()
    utilisateur = next(
        u for u in admin.get("utilisateurs").json()["elements"] if u["email"].startswith("agent")
    )
    corps = {c: utilisateur[c] for c in ("nom", "email", "role")}
    reponse = admin.put(
        f"utilisateurs/{utilisateur['id']}",
        params={"version": utilisateur["version"]},
        json=corps | {"agences": [str(i) for i in agences.values()]},
    )
    assert reponse.status_code == 200, reponse.text
    # La session peut avoir été fermée par ce changement.
    suite = recevoir(connecter(Role.AGENT, "SFX"), copie)
    assert suite["repartir"]
    assert len(suite["dossiers"]) == 1


def test_repere_d_une_base_restauree(connecter, dossier):
    dossier()
    client = connecter()
    copie = recevoir(client)
    assert recevoir(client, copie, depuis=copie["repere"] + 1000)["repartir"]


def test_tiers_supprime_et_compte_bancaire_masque(connecter):
    client = connecter()
    base = {"est_client": True, "rib": "04018104003691234242"}
    essai = client.post("tiers", json=base | {"raison_sociale": "A"})
    if essai.status_code != 201:
        cle = 97 - int("040181040036912342") * 100 % 97
        base["rib"] = f"040181040036912342{cle:02d}"
        essai = client.post("tiers", json=base | {"raison_sociale": "A"})
    tiers = essai.json()
    copie = recevoir(client)
    assert copie["tiers"][0]["rib"].startswith("••••")
    client.delete(f"tiers/{tiers['id']}", params={"version": tiers["version"]})
    assert recevoir(client, copie)["supprimes"] == [tiers["id"]]


def test_vieux_dossier_cloture_non_copie(connecter, dossier, proprietaire):
    ancien, recent = dossier(), dossier()
    with proprietaire.begin() as base:
        base.execute(text("UPDATE dossier SET statut = 'cloture'"))
        base.execute(
            text("UPDATE changement SET date = now() - interval '31 days' WHERE objet_id = :i"),
            {"i": ancien["id"]},
        )
    copie = recevoir(connecter())
    assert [p["dossier"]["id"] for p in copie["dossiers"]] == [recent["id"]]


def test_envoi_par_lots(connecter, dossier, moteur):
    connecter()
    ids = [dossier()["id"] for _ in range(3)]
    recus, repere, perimetre = [], 0, ""
    with Session(moteur) as session:
        acteur = Acteur(session.query(Utilisateur).first(), None)
        for _ in range(4):
            lot = changements(session, acteur, repere, perimetre, lot_dossiers=1)
            recus += [str(p.dossier.id) for p in lot.dossiers]
            repere, perimetre = lot.repere, lot.perimetre
            if not lot.reste:
                break
    assert recus == ids


def test_usage_hors_ligne_interdit(connecter, dossier, monkeypatch):
    dossier()
    client = connecter()
    monkeypatch.setenv("TRANSIVAR_HORS_LIGNE_JOURS", "0")
    lire_configuration.cache_clear()
    copie = recevoir(client)
    assert copie["jours"] == 0
    assert copie["dossiers"] == copie["tiers"] == []
    monkeypatch.undo()
    lire_configuration.cache_clear()


def test_numeros_dans_l_ordre_des_validations(connecter, dossier):
    """Des écritures simultanées ne font jamais passer un poste à côté d'un changement."""
    client = connecter()
    ids = [dossier()["id"] for _ in range(4)]
    copie = recevoir(client)
    vus = set()

    def ecrire(id_):
        for n in range(4):
            assert client.post(f"dossiers/{id_}/notes", json={"texte": f"n{n}"}).status_code == 204

    with ThreadPoolExecutor(4) as fils:
        travaux = [fils.submit(ecrire, i) for i in ids]
        while not all(t.done() for t in travaux):
            copie = recevoir(client, copie)
            vus |= {
                (p["dossier"]["id"], e["texte"])
                for p in copie["dossiers"]
                for e in p["dossier"]["evenements"]
            }
        for travail in travaux:
            travail.result()
    copie = recevoir(client, copie)
    vus |= {
        (p["dossier"]["id"], e["texte"])
        for p in copie["dossiers"]
        for e in p["dossier"]["evenements"]
    }
    assert {(i, f"n{n}") for i in ids for n in range(4)} <= vus


# Saisies des postes


def test_dossier_complet_cree_sans_connexion(connecter, agences):
    client = connecter(Role.AGENT)
    tiers, dossier, conteneur = (str(uuid4()) for _ in range(3))
    creer = {"action": "creer"}
    saisie = {"raison_sociale": "Nouveau", "est_client": True}
    assert envoyer(client, **creer, objet="tiers", id=tiers, valeurs=saisie).status_code == 200
    valeurs = {
        "agence_id": str(agences["TUN"]),
        "sens": "import",
        "mode": "maritime",
        "client_id": tiers,
    }
    reponse = envoyer(client, **creer, objet="dossier", id=dossier, valeurs=valeurs).json()
    assert reponse["numero"].startswith("TUN-IMP-")
    dans = {**creer, "dossier_id": dossier}
    boite = {"numero": "MSCU6639870", "type": "40HC"}
    assert (
        envoyer(client, **dans, objet="conteneur", id=conteneur, valeurs=boite).status_code == 200
    )
    article = {"designation": "Fil", "quantite": "2", "valeur": "3", "conteneurs": [conteneur]}
    assert envoyer(client, **dans, objet="marchandise", valeurs=article).status_code == 200
    hier = str(datetime.now(UTC) - timedelta(days=1))
    note = {"texte": "Vu le client"}
    assert (
        envoyer(
            client, **dans, objet="note", valeurs=note, fait_le=hier, hors_ligne=True
        ).status_code
        == 200
    )
    piece = envoyer(
        client,
        ("f.pdf", _pdf("x")),
        **dans,
        objet="document",
        valeurs={"type": "FACTURE_COMMERCIALE"},
    )
    assert piece.status_code == 200, piece.text
    lu = client.get(f"dossiers/{dossier}").json()
    assert lu["marchandises"][0]["conteneurs"] == [conteneur]
    assert any("Vu le client\nÉcrite sans connexion" in e["texte"] for e in lu["evenements"])
    assert len(client.get(f"dossiers/{dossier}/documents").json()["documents"]) == 1


def test_meme_envoi_repete_applique_une_seule_fois(connecter, dossier):
    client, cree = connecter(), dossier()
    envoi = {
        "cle": str(uuid4()),
        "objet": "note",
        "action": "creer",
        "dossier_id": cree["id"],
        "valeurs": {"texte": "Une fois"},
    }
    with ThreadPoolExecutor(3) as fils:
        reponses = list(fils.map(lambda _: envoyer(client, **envoi), range(3)))
    assert [r.status_code for r in reponses] == [200] * 3
    assert len({r.text for r in reponses}) == 1
    textes = [e["texte"] for e in client.get(f"dossiers/{cree['id']}").json()["evenements"]]
    assert textes.count("Une fois") == 1
    # La clé d'un autre utilisateur ne révèle rien.
    assert envoyer(connecter(Role.AGENT), **envoi).status_code == 404


def test_fusion_de_champs_differents(connecter, dossier):
    admin, agent, cree = connecter(), connecter(Role.AGENT), dossier()
    chemin = f"dossiers/{cree['id']}"
    saisie = {"agence_id", "sens", "mode", "devise"}
    corps = {c: cree[c] for c in saisie} | {"client_id": cree["client"]["id"], "incoterm": "FOB"}
    assert admin.put(chemin, params={"version": 1}, json=corps).status_code == 200

    base, valeurs = {"reference_client": None}, {"reference_client": "CMD-9"}
    fusion = modifier(agent, "dossier", cree, base, valeurs).json()
    assert fusion["etat"] == "fusionnee"
    lu = admin.get(chemin).json()
    assert (lu["incoterm"], lu["reference_client"]) == ("FOB", "CMD-9")
    assert "fusion" in actions(admin)


def test_conflit_sur_le_meme_champ_puis_choix(connecter, dossier, marchandise):
    admin, declarant, cree = connecter(), connecter(Role.DECLARANT), dossier()
    article = marchandise(cree["id"])
    dans = {"dossier_id": cree["id"]}
    changement = {"designation": "Tissu bleu", "quantite": "100", "valeur": "1000"}
    chemin = f"dossiers/{cree['id']}/marchandises/{article['id']}"
    assert admin.put(chemin, params={"version": 1}, json=changement).status_code == 200

    base = {"designation": "Tissu", "colis": None, "valeur": "1000"}
    valeurs = {"designation": "Tissu rouge", "colis": 4, "valeur": "1000.000"}
    reponse = modifier(declarant, "marchandise", article, base, valeurs, **dans).json()
    assert reponse["etat"] == "conflit"
    (conflit,) = reponse["conflits"]
    assert (conflit["champ"], conflit["serveur"], conflit["poste"]) == (
        "designation",
        "Tissu bleu",
        "Tissu rouge",
    )
    assert conflit["auteur"].startswith("administrateur")
    assert conflit["date"]
    # Rien n'a été enregistré, même le champ sans conflit.
    lu = admin.get(f"dossiers/{cree['id']}").json()["marchandises"][0]
    assert (lu["designation"], lu["colis"], lu["version"]) == ("Tissu bleu", None, 2)

    base["designation"] = "Tissu bleu"
    choix = modifier(declarant, "marchandise", lu, base, valeurs, **dans, resolution=True).json()
    assert choix["etat"] == "appliquee"
    lu = admin.get(f"dossiers/{cree['id']}").json()["marchandises"][0]
    assert (lu["designation"], lu["colis"]) == ("Tissu rouge", 4)
    assert "conflit_resolu" in actions(admin)


def test_saisie_combinee_controlee_en_entier(connecter, dossier, marchandise):
    """Deux changements corrects séparément peuvent être impossibles ensemble."""
    client, cree = connecter(), dossier()
    article = marchandise(cree["id"], poids_brut="10", poids_net="5")
    chemin = f"dossiers/{cree['id']}/marchandises/{article['id']}"
    corps = {"designation": "Tissu", "quantite": "100", "valeur": "1000", "poids_brut": "6"}
    client.put(chemin, params={"version": 1}, json=corps | {"poids_net": "5"})
    reponse = modifier(
        client,
        "marchandise",
        article,
        {"poids_net": "5"},
        {"poids_net": "8"},
        dossier_id=cree["id"],
    )
    assert reponse.status_code == 422
    assert "poids net" in reponse.json()["details"][0]["message"]


def test_modifier_un_element_supprime(connecter, dossier, marchandise):
    client, cree = connecter(), dossier()
    article = marchandise(cree["id"])
    client.delete(f"dossiers/{cree['id']}/marchandises/{article['id']}", params={"version": 1})
    reponse = modifier(
        client, "marchandise", article, {"colis": None}, {"colis": 1}, dossier_id=cree["id"]
    )
    assert reponse.status_code == 409
    assert "supprimé" in reponse.json()["message"]


def test_dossier_cloture_refuse_la_saisie(connecter, dossier):
    client, cree = connecter(), dossier()
    client.post(
        f"dossiers/{cree['id']}/statut",
        params={"version": 1},
        json={"statut": "cloture", "motif": "Fini"},
    )
    reponse = envoyer(
        client,
        objet="expedition",
        action="creer",
        dossier_id=cree["id"],
        valeurs=EXPEDITION,
    )
    assert reponse.status_code == 409
    assert "clôturé" in reponse.json()["message"]


def test_droits_controles_a_l_envoi(connecter, dossier):
    cree = dossier()
    valeurs = {"objet": "expedition", "action": "creer", "dossier_id": cree["id"]}
    for role, code, attendu in (
        (Role.CONSULTATION, "TUN", 403),
        (Role.DECLARANT, "TUN", 403),
        (Role.AGENT, "SFX", 404),
        (Role.AGENT, "TUN", 200),
    ):
        reponse = envoyer(connecter(role, code), **valeurs, valeurs=EXPEDITION)
        assert reponse.status_code == attendu, (role, reponse.text)


def test_envois_mal_formes(connecter, dossier):
    client, cree = connecter(), dossier()
    dans = {"action": "creer", "dossier_id": cree["id"]}
    assert client.post("synchronisation/operations", data={"operation": "{"}).status_code == 422
    assert envoyer(client, objet="autre", action="creer", valeurs={}).status_code == 422
    assert envoyer(client, objet="note", action="creer", valeurs={"texte": "a"}).status_code == 422
    sans_fichier = envoyer(
        client, **dans, objet="document", valeurs={"type": "FACTURE_COMMERCIALE"}
    )
    assert sans_fichier.status_code == 422
    inconnu = modifier(client, "dossier", cree, {}, {"numero": "X"})
    assert inconnu.status_code == 409
    # Aucun de ces refus ne laisse de trace qui bloquerait un nouvel envoi.
    assert client.get(f"dossiers/{cree['id']}").json()["version"] == cree["version"]


def test_matricule_absent_des_receptions(connecter, moteur):
    client = connecter()
    valeurs = {"raison_sociale": "Secret", "est_client": True, "matricule_fiscal": "1234567AAM000"}
    assert envoyer(client, objet="tiers", action="creer", valeurs=valeurs).status_code == 200
    with moteur.connect() as base:
        assert "1234567" not in str(base.execute(text("SELECT resultat FROM operation_sync")).all())
