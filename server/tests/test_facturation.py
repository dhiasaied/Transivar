"""Frais, factures, avoirs et paiements : montants, numérotation et protections."""

import io
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session
from test_rapports import lignes as lire_excel
from transivar_server.modules.agences.demo import creer_agences
from transivar_server.modules.dossiers.demo import creer_dossiers
from transivar_server.modules.facturation.demo import creer_factures
from transivar_server.modules.facturation.lettres import dinars
from transivar_server.modules.tiers.demo import creer_tiers
from transivar_shared.acces import Role
from transivar_shared.facturation import Categorie, calculer_totaux

AUJOURDHUI = date.today()
ANNEE = AUJOURDHUI.year
SOCIETE = {
    "raison_sociale": "Transit Essai",
    "matricule_fiscal": "1000009Z/A/M/000",
    "adresse": "1 rue du Port",
    "ville": "Radès",
    "timbre": "1.000",
    "pied": "Merci de votre confiance.",
}
DROITS = {
    "categorie": "debours",
    "libelle": "Droits et taxes",
    "date_frais": str(AUJOURDHUI),
    "prix_unitaire": "1000",
    "reference": "Q-1",
}
HONORAIRES = {
    "categorie": "honoraires",
    "libelle": "Dédouanement",
    "date_frais": str(AUJOURDHUI),
    "quantite": "2",
    "prix_unitaire": "100.005",
    "taux_tva": "19",
}


@pytest.fixture
def societe(connecter):
    reponse = connecter().put("administration/facturation?version=0", json=SOCIETE)
    assert reponse.status_code == 200, reponse.text
    return reponse.json()


@pytest.fixture
def ouvrir(connecter, dossier):
    """Dossier dont le client porte toutes les mentions obligatoires."""

    def creer(*frais):
        cree = dossier()
        client = connecter()
        fiche = client.get(f"tiers/{cree['client']['id']}").json()
        if not fiche["adresse"]:
            valeurs = {
                "raison_sociale": "Client test",
                "est_client": True,
                "est_transporteur": True,
                "adresse": "5 rue du Client",
                "ville": "Sfax",
                "matricule_fiscal": "1234567A/A/M/000",
            }
            chemin = f"tiers/{fiche['id']}?version={fiche['version']}"
            assert client.put(chemin, json=valeurs).status_code == 200
        chemin = f"dossiers/{cree['id']}"
        for f in frais:
            reponse = client.post(f"{chemin}/frais", json=f)
            assert reponse.status_code == 201, reponse.text
        return chemin

    return creer


def ids(client, chemin):
    return [f["id"] for f in client.get(f"{chemin}/facturation").json()["frais"]]


@pytest.fixture
def facturer(connecter, societe, ouvrir):
    def creer(*frais, **valeurs):
        client = connecter()
        chemin = ouvrir(*(frais or (DROITS, HONORAIRES)))
        reponse = client.post(f"{chemin}/factures", json={"frais": ids(client, chemin)} | valeurs)
        assert reponse.status_code == 201, reponse.text
        return reponse.json()

    return creer


def payer(client, facture, montant, **valeurs):
    base = {"montant": montant, "date_paiement": str(AUJOURDHUI), "mode": "virement"}
    return client.post(f"factures/{facture['id']}/paiements", json=base | valeurs)


def crediter(client, facture, *montants, **valeurs):
    lignes = [
        {"ligne_id": ligne["id"], "montant_ht": m}
        for ligne, m in zip(facture["lignes"], montants, strict=False)
        if m
    ]
    corps = {"motif": "Erreur", "lignes": lignes} | valeurs
    return client.post(f"factures/{facture['id']}/avoirs", json=corps)


def relire(client, facture):
    return client.get(f"factures/{facture['id']}").json()


# Montants


def test_totaux_et_mentions(facturer):
    facture = facturer()
    totaux = facture["totaux"]
    # 2 x 100,005 = 200,010 ; TVA 38,0019 arrondie au millime.
    assert (totaux["debours"], totaux["honoraires"]) == ("1000.000", "200.010")
    assert totaux["taxes"] == [{"taux": "19.00", "base": "200.010", "montant": "38.002"}]
    assert (totaux["timbre"], totaux["total"]) == ("1.000", "1239.012")
    assert facture["numero"] == f"TUN-FAC-{ANNEE}-00001"
    assert facture["solde"] == facture["total"]
    assert facture["echeance"] == str(AUJOURDHUI + timedelta(days=30))
    assert facture["emetteur"]["matricule_fiscal"] == "1000009ZAM000"
    assert facture["destinataire"]["adresse"] == "5 rue du Client"
    assert [ligne["categorie"] for ligne in facture["lignes"]] == ["debours", "honoraires"]


def test_avoirs_partiels_rendent_exactement_la_tva():
    H = Categorie.HONORAIRES
    taux = Decimal(19)
    parts = [Decimal("33.333"), Decimal("33.333"), Decimal("33.337")]
    entier = calculer_totaux([(H, taux, sum(parts))], Decimal(0))
    deja, rendu = [], Decimal(0)
    for part in parts:
        rendu += calculer_totaux([(H, taux, part)], Decimal(0), deja).total
        deja.append((H, taux, part))
    assert rendu == entier.total


@pytest.mark.parametrize(
    ("montant", "attendu"),
    [
        ("0.500", "zéro dinar et cinq cents millimes"),
        ("1", "un dinar"),
        ("71.001", "soixante et onze dinars et un millime"),
        ("80", "quatre-vingts dinars"),
        ("81", "quatre-vingt-un dinars"),
        ("91.080", "quatre-vingt-onze dinars et quatre-vingts millimes"),
        ("200", "deux cents dinars"),
        ("1234.500", "mille deux cent trente-quatre dinars et cinq cents millimes"),
        ("80200", "quatre-vingt mille deux cents dinars"),
        ("200000", "deux cent mille dinars"),
        ("1000000", "un million de dinars"),
        ("2000201", "deux millions deux cent un dinars"),
    ],
)
def test_montant_en_lettres(montant, attendu):
    assert dinars(Decimal(montant)) == attendu


# Frais


@pytest.mark.parametrize(
    "valeurs",
    [
        DROITS | {"taux_tva": "19"},
        HONORAIRES | {"taux_tva": "12"},
        HONORAIRES | {"prix_unitaire": "0"},
        HONORAIRES | {"quantite": "0.001", "prix_unitaire": "0.001"},
    ],
)
def test_frais_refuse(connecter, ouvrir, valeurs):
    assert connecter().post(f"{ouvrir()}/frais", json=valeurs).status_code == 422


def test_frais_modifiable_jusqu_a_la_facture(connecter, societe, ouvrir):
    client, chemin = connecter(), ouvrir(DROITS, HONORAIRES)
    frais = client.get(f"{chemin}/facturation").json()["frais"]
    un = f"{chemin}/frais/{frais[1]['id']}?version="
    reponse = client.put(un + "1", json=HONORAIRES | {"prix_unitaire": "50"})
    assert reponse.json()["frais"][1]["montant_ht"] == "100.000"
    assert client.put(un + "1", json=HONORAIRES).status_code == 409
    assert client.delete(f"{chemin}/frais/{frais[0]['id']}?version=1").status_code == 204
    client.post(f"{chemin}/factures", json={"frais": [frais[1]["id"]]})
    refuse = client.put(un + "2", json=HONORAIRES)
    assert refuse.status_code == 409
    assert "TUN-FAC" in refuse.json()["message"]
    assert client.delete(un + "2").status_code == 409


def test_cloture_signale_les_frais_a_facturer(connecter, societe, ouvrir):
    client, chemin = connecter(), ouvrir(DROITS)

    def cloturer():
        etat = client.get(chemin).json()
        for statut in ("en_cours", "cloture"):
            reponse = client.post(
                f"{chemin}/statut?version={etat['version']}", json={"statut": statut}
            )
            if reponse.status_code == 200:
                etat = reponse.json()
        return reponse

    refus = cloturer()
    assert "Frais à facturer : 1." in [d["message"] for d in refus.json()["details"]]
    client.post(f"{chemin}/factures", json={"frais": ids(client, chemin)})
    details = cloturer().json().get("details") or []
    assert not any("Frais" in d["message"] for d in details)


# Émission


def test_mentions_manquantes_bloquent_l_emission(connecter, dossier):
    client = connecter()
    chemin = f"dossiers/{dossier()['id']}"
    client.post(f"{chemin}/frais", json=DROITS)
    obstacles = client.get(f"{chemin}/facturation").json()["obstacles"]
    assert len(obstacles) == 3
    reponse = client.post(f"{chemin}/factures", json={"frais": ids(client, chemin)})
    assert reponse.status_code == 409
    assert [d["message"] for d in reponse.json()["details"]] == obstacles


def test_un_frais_ne_se_facture_qu_une_fois(connecter, societe, ouvrir):
    client, chemin = connecter(), ouvrir(DROITS)
    demande = {"id": str(uuid4()), "frais": ids(client, chemin)}
    premiere = client.post(f"{chemin}/factures", json=demande).json()
    # Même demande renvoyée après une coupure : même facture.
    assert client.post(f"{chemin}/factures", json=demande).json()["numero"] == premiere["numero"]
    autre = client.post(f"{chemin}/factures", json=demande | {"id": str(uuid4())})
    assert autre.status_code == 409
    assert client.get("factures").json()["total"] == 1


def test_numerotation_continue_sous_acces_simultanes(connecter, societe, ouvrir, moteur):
    """Vingt émissions à la fois, dont certaines refusées, sur plusieurs dossiers."""
    client = connecter()
    chemins = [ouvrir(*[DROITS] * 4) for _ in range(4)]
    demandes = [(c, [f]) for c in chemins for f in ids(client, c)]
    # Quatre frais demandés deux fois : un seul des deux envois peut réussir.
    demandes += [(c, ids(client, c)[:1]) for c in chemins]

    def emettre(demande):
        chemin, frais = demande
        return client.post(f"{chemin}/factures", json={"frais": frais})

    with ThreadPoolExecutor(8) as fils:
        reponses = list(fils.map(emettre, demandes))
    assert sorted(r.status_code for r in reponses) == [201] * 16 + [409] * 4
    with Session(moteur) as session:
        lignes = session.execute(text("SELECT rang, numero FROM facture ORDER BY rang")).all()
    assert [ligne.rang for ligne in lignes] == list(range(1, 17))
    assert lignes[-1].numero == f"TUN-FAC-{ANNEE}-00016"


def test_client_modifie_apres_l_emission(connecter, facturer):
    client, facture = connecter(), facturer()
    fiche = client.get("tiers", params={"q": "client test"}).json()["elements"][0]
    nouvelle = {"raison_sociale": "Nouveau nom", "est_client": True, "ville": "Tunis"}
    chemin = f"tiers/{fiche['id']}?version={fiche['version']}"
    assert client.put(chemin, json=nouvelle).status_code == 200
    assert relire(client, facture)["destinataire"] == facture["destinataire"]


# Protections de la base


@pytest.mark.parametrize(
    "requete",
    [
        "UPDATE facture SET total = 0",
        "UPDATE facture_ligne SET libelle = 'x'",
        "UPDATE paiement SET montant = 1",
        "DELETE FROM facture",
        "DELETE FROM paiement",
    ],
)
def test_piece_emise_immuable(moteur, facturer, requete):
    facturer()
    with moteur.connect() as connexion, pytest.raises(ProgrammingError):
        connexion.execute(text(requete))


COPIE = """
    INSERT INTO facture SELECT (f).* FROM (
        SELECT jsonb_populate_record(facture, CAST(:v AS jsonb)) AS f FROM facture LIMIT 1
    ) AS copie
"""


@pytest.mark.parametrize("rang", [1, 3])
def test_base_refuse_un_doublon_ou_un_trou(moteur, facturer, rang):
    facturer()
    valeurs = f'{{"id": "{uuid4()}", "rang": {rang}, "numero": "X-{rang}"}}'
    with moteur.connect() as connexion, pytest.raises(IntegrityError):
        connexion.execute(text(COPIE), {"v": valeurs})


def test_base_refuse_une_date_en_arriere(moteur, facturer):
    facturer()
    hier = AUJOURDHUI - timedelta(days=1)
    valeurs = f'{{"id": "{uuid4()}", "rang": 2, "numero": "X-2", "date_emission": "{hier}"}}'
    with moteur.connect() as connexion, pytest.raises(IntegrityError, match="date"):
        connexion.execute(text(COPIE), {"v": valeurs})


def test_base_refuse_une_ligne_ajoutee(moteur, facturer):
    facturer()
    requete = """
        INSERT INTO facture_ligne SELECT gen_random_uuid(), facture_id, 9, frais_id, NULL,
        categorie, libelle, reference, quantite, prix_unitaire, taux_tva, montant_ht
        FROM facture_ligne LIMIT 1
    """
    with Session(moteur) as session:
        session.execute(text(requete))
        with pytest.raises(IntegrityError, match="lignes"):
            session.commit()


def test_identites_chiffrees_dans_la_base(moteur, facturer):
    facturer()
    with moteur.connect() as connexion:
        contenu = bytes(connexion.scalar(text("SELECT parties FROM facture")))
    assert b"1000009Z" not in contenu
    assert b"Transit" not in contenu


# Avoirs


def test_avoir_partiel_puis_total(connecter, facturer):
    client, facture = connecter(), facturer()
    partiel = crediter(client, facture, None, "100")
    assert partiel.status_code == 201, partiel.text
    avoir = partiel.json()
    assert (avoir["numero"], avoir["total"]) == (f"TUN-AVO-{ANNEE}-00001", "119.000")
    assert avoir["origine_numero"] == facture["numero"]
    assert relire(client, facture)["solde"] == "1120.012"
    trop = crediter(client, facture, None, "100.011")
    assert trop.status_code == 409
    assert "100.010" in trop.json()["message"]
    reste = crediter(client, facture, "1000", "100.010", timbre=True)
    assert reste.status_code == 201, reste.text
    lue = relire(client, facture)
    assert (lue["solde"], lue["timbre_repris"], len(lue["avoirs"])) == ("0.000", True, 2)
    assert crediter(client, facture, timbre=True).status_code == 409


def test_frais_repris_en_entier_se_refacture(connecter, facturer):
    client, facture = connecter(), facturer(DROITS)
    chemin = f"dossiers/{facture['dossier_id']}"
    crediter(client, facture, "400")
    assert client.get(f"{chemin}/facturation").json()["frais"][0]["facture_numero"]
    crediter(client, facture, "600")
    assert client.get(f"{chemin}/facturation").json()["frais"][0]["facture_numero"] is None
    seconde = client.post(f"{chemin}/factures", json={"frais": ids(client, chemin)})
    assert seconde.json()["numero"].endswith("-00002")


def test_avoir_refuse(connecter, facturer):
    client, facture = connecter(), facturer()
    ligne = {"ligne_id": facture["lignes"][0]["id"], "montant_ht": "1"}
    chemin = f"factures/{facture['id']}/avoirs"
    for corps in (
        {"motif": "x", "lignes": []},
        {"motif": "", "lignes": [ligne]},
        {"motif": "x", "lignes": [ligne, ligne]},
        {"motif": "x", "lignes": [ligne | {"ligne_id": str(uuid4())}]},
    ):
        assert client.post(chemin, json=corps).status_code == 422
    avoir = crediter(client, facture, "10").json()
    assert crediter(client, avoir, "1").status_code == 409
    assert payer(client, avoir, "1").status_code == 409


# Paiements


def test_paiements_jusqu_au_solde(connecter, facturer):
    client, facture = connecter(), facturer(DROITS)
    cle = str(uuid4())
    for _ in range(2):
        # Envoyé deux fois après une coupure, compté une fois.
        assert payer(client, facture, "400", id=cle).json()["solde"] == "601.000"
    assert payer(client, facture, "601.001").status_code == 422
    retenue = payer(client, facture, "15", mode="retenue", reference="CERT-1").json()
    assert retenue["solde"] == "586.000"
    assert payer(client, facture, "586").json()["solde"] == "0.000"
    assert payer(client, facture, "1").status_code == 409
    assert client.get("factures?etat=soldee").json()["total"] == 1


def test_paiements_simultanes_ne_depassent_pas_le_solde(connecter, facturer):
    client, facture = connecter(), facturer(DROITS)
    with ThreadPoolExecutor(4) as fils:
        codes = list(fils.map(lambda _: payer(client, facture, "1001").status_code, range(4)))
    assert sorted(codes) == [201, 409, 409, 409]


def test_dates_de_paiement(connecter, facturer):
    client, facture = connecter(), facturer(DROITS)
    for ecart in (-1, 1):
        jour = str(AUJOURDHUI + timedelta(days=ecart))
        assert payer(client, facture, "1", date_paiement=jour).status_code == 422


def test_annuler_un_paiement(connecter, facturer):
    client, facture = connecter(), facturer(DROITS)
    paiement = payer(client, facture, "1001").json()["paiements"][0]
    chemin = f"factures/{facture['id']}/paiements/{paiement['id']}/annuler?version=1"
    assert client.post(chemin, json={"motif": ""}).status_code == 422
    lue = client.post(chemin, json={"motif": "Chèque sans provision"}).json()
    assert lue["solde"] == "1001.000"
    assert lue["paiements"][0]["motif_annulation"] == "Chèque sans provision"
    assert client.post(chemin, json={"motif": "encore"}).status_code == 409


def test_rembourser_apres_un_avoir(connecter, facturer):
    client, facture = connecter(), facturer(DROITS)
    assert payer(client, facture, "1", remboursement=True).status_code == 409
    payer(client, facture, "1001")
    crediter(client, facture, "300")
    assert relire(client, facture)["solde"] == "-300.000"
    assert client.get("factures/compte").json()["a_rembourser"] == "300.000"
    assert payer(client, facture, "301", remboursement=True).status_code == 422
    assert payer(client, facture, "300", remboursement=True).json()["solde"] == "0.000"


# Listes, droits, documents


def test_etats_et_recherche(connecter, facturer, proprietaire):
    client = connecter()
    facture = facturer(DROITS)
    crediter(client, facture, "1")

    def total(**parametres):
        return client.get("factures", params=parametres).json()["total"]

    assert (total(), total(etat="a_encaisser"), total(etat="avoir")) == (2, 1, 1)
    assert total(etat="en_retard") == 0
    with proprietaire.begin() as connexion:
        connexion.execute(
            text("UPDATE facture SET echeance = echeance - 60 WHERE genre = 'facture'")
        )
    assert (total(etat="en_retard"), total(etat="a_encaisser")) == (1, 0)
    compte = client.get("factures/compte").json()
    assert (compte["en_retard"], compte["montant_en_retard"]) == (1, "1000.000")
    assert (total(q="client test"), total(q="fac 00001"), total(q="absent")) == (2, 1, 0)


def test_droits_par_role(connecter, facturer):
    facture = facturer(DROITS)
    chemin = f"dossiers/{facture['dossier_id']}"
    attendus = {
        Role.COMPTABLE: (201, 201),
        Role.AGENT: (201, 403),
        Role.DECLARANT: (403, 403),
        Role.CONSULTATION: (403, 403),
    }
    for role, codes in attendus.items():
        client = connecter(role)
        assert relire(client, facture)["numero"] == facture["numero"]
        obtenus = (
            client.post(f"{chemin}/frais", json=DROITS).status_code,
            payer(client, facture, "1").status_code,
        )
        assert obtenus == codes, role
        assert client.get("administration/facturation").status_code == 403
    ailleurs = connecter(Role.COMPTABLE, "SFX")
    assert ailleurs.get("factures").json()["total"] == 0
    for lien in ("", "/pdf"):
        assert ailleurs.get(f"factures/{facture['id']}{lien}").status_code == 404
    assert payer(ailleurs, facture, "1").status_code == 404
    assert ailleurs.get(f"{chemin}/facturation").status_code == 404


def test_reglage_version(connecter, societe):
    client = connecter()
    assert client.put("administration/facturation?version=0", json=SOCIETE).status_code == 409
    modifie = client.put(
        "administration/facturation?version=1", json=SOCIETE | {"delai_paiement": 60}
    )
    assert modifie.json()["delai_paiement"] == 60


def lire_pdf(reponse):
    assert reponse.status_code == 200, reponse.text
    pages = PdfReader(io.BytesIO(reponse.content)).pages
    return " ".join("\n".join(p.extract_text() for p in pages).replace("\xa0", " ").split())


def test_pdf(connecter, facturer):
    client, facture = connecter(), facturer(mention="TVA suspendue, attestation 12")
    contenu = lire_pdf(client.get(f"factures/{facture['id']}/pdf"))
    for attendu in (
        f"Facture {facture['numero']}",
        "Transit Essai",
        "Matricule fiscal : 1000009ZAM000",
        "5 rue du Client",
        "TVA 19 % sur 200,010",
        f"Émise le {AUJOURDHUI:%d/%m/%Y} par",
        "1 239,012",
        "mille deux cent trente-neuf dinars et douze millimes",
        "TVA suspendue, attestation 12",
        "Merci de votre confiance.",
    ):
        assert attendu in contenu, attendu
    avoir = crediter(client, facture, "10").json()
    contenu = lire_pdf(client.get(f"factures/{avoir['id']}/pdf"))
    assert "Arrêté le présent avoir" in contenu
    assert facture["numero"] in contenu


def test_rapports(connecter, facturer):
    client, facture = connecter(), facturer()
    crediter(client, facture, None, "100")
    payer(client, facture, "500")

    def rapport(nom):
        reponse = client.get(f"rapports/{nom}", params={"format": "xlsx"})
        assert reponse.status_code == 200, reponse.text
        assert client.get(f"rapports/{nom}").content.startswith(b"%PDF")
        synthese = {ligne[0]: ligne[1] for ligne in lire_excel(reponse.content, 1)}
        return lire_excel(reponse.content), synthese

    factures, synthese = rapport("factures")
    assert [ligne[-1] for ligne in factures[1:]] == [-119, 1239.012]
    assert synthese["TVA 19 %"] == pytest.approx(19.002)
    assert synthese["Total (TND)"] == pytest.approx(1120.012)
    assert rapport("paiements")[1]["Virement"] == 500
    creances, synthese = rapport("creances")
    assert creances[1][-1] == pytest.approx(620.012)
    assert synthese["Non échu"] == pytest.approx(620.012)


def test_facturer_ne_relance_pas_les_postes(connecter, societe, ouvrir):
    client, chemin = connecter(), ouvrir()

    def repere():
        parametres = {"depuis": 0, "perimetre": ""}
        return client.get("synchronisation/changements", params=parametres).json()["repere"]

    avant = repere()
    client.post(f"{chemin}/frais", json=DROITS)
    assert repere() == avant


def test_demonstration(moteur, proprietaire, connecter):
    with Session(moteur) as session:
        creer_agences(session)
        creer_tiers(session)
        session.flush()
        creer_dossiers(session)
        session.flush()
        ajoutees = creer_factures(session)
        session.commit()
        assert (ajoutees, creer_factures(session)) == (5, 0)
    client = connecter()
    etats = {e: client.get(f"factures?etat={e}").json()["total"] for e in ("soldee", "avoir")}
    assert etats == {"soldee": 1, "avoir": 1}
