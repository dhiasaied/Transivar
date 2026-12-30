from datetime import date, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session
from test_declarations import Dossier as Poste
from test_declarations import dossier_pret  # noqa: F401
from test_documents import deposer
from transivar_server.modules.documents.demo import _pdf
from transivar_server.modules.echeances.calcul import ajouter_mois, recalculer_perimes
from transivar_server.modules.echeances.conteneurs import facturer
from transivar_server.modules.echeances.veille import Veille
from transivar_shared.acces import Role
from transivar_shared.echeances import Tranche
from transivar_shared.regles import ContenuRegles, Delai

AUJOURDHUI = date.today()


def il_y_a(jours):
    return str(AUJOURDHUI - timedelta(days=jours))


@pytest.fixture
def tarif(connecter):
    """40 par jour pendant 5 jours, puis 80 ; 7 jours francs, premier jour compris."""

    def creer(transporteur_id, **valeurs):
        base = {
            "transporteur_id": transporteur_id,
            "nature": "combine",
            "debut": "2020-01-01",
            "franchise": 7,
            "devise": "USD",
            "tranches": [{"jours": 5, "montant": "40"}, {"montant": "80"}],
        }
        return connecter().post("tarifs-conteneurs", json=base | valeurs)

    return creer


@pytest.fixture
def conteneur(connecter, dossier, tarif):
    """Dossier avec un conteneur déchargé il y a 15 jours chez un transporteur tarifé."""

    def creer(avec_tarif=True, **valeurs):
        client = connecter()
        cree = dossier()
        chemin = f"dossiers/{cree['id']}"
        transporteur = cree["client"]["id"]
        if avec_tarif:
            reponse = tarif(transporteur)
            assert reponse.status_code in (201, 409), reponse.text
        voyage = {"mode": "maritime", "transporteur_id": transporteur}
        assert client.post(f"{chemin}/expeditions", json=voyage).status_code == 201
        base = {"numero": "MSCU6639870", "type": "40HC", "dechargement": il_y_a(15)}
        reponse = client.post(f"{chemin}/conteneurs", json=base | valeurs)
        assert reponse.status_code == 201, reponse.text
        return chemin

    return creer


def echeances(client, chemin):
    return client.get(f"{chemin}/echeances").json()


def par_libelle(client, chemin, debut):
    return next((e for e in echeances(client, chemin) if e["libelle"].startswith(debut)), None)


def test_frais_par_tranches():
    tranches = [Tranche(jours=5, montant=Decimal(40)), Tranche(montant=Decimal(80))]
    attendus = {0: 0, 1: 40, 5: 200, 6: 280, 9: 520}
    assert {j: facturer(j, tranches) for j in attendus} == attendus


def test_mois_plus_court():
    assert ajouter_mois(date(2026, 8, 31), 6) == date(2027, 2, 28)
    assert ajouter_mois(date(2026, 1, 15), -11) == date(2025, 2, 15)


def test_delai_incoherent():
    base = {"code": "ABC", "libelle": "x", "duree": 1, "fin": "depot"}
    with pytest.raises(ValidationError):
        Delai(**base, depart="etape")
    with pytest.raises(ValidationError):
        Delai(**base, depart="pieces")
    with pytest.raises(ValidationError):
        ContenuRegles(delais=[Delai(**base, depart="etape", depart_code="INCONNUE")])


def test_surestaries_puis_restitution(connecter, conteneur):
    client, chemin = connecter(), conteneur()
    due = par_libelle(client, chemin, "Restituer")
    # Déchargé il y a 15 jours : 7 jours francs, puis 9 jours dus.
    assert due["date_limite"] == il_y_a(9)
    assert (Decimal(due["montant"]), due["devise"]) == (Decimal(520), "USD")

    fiche = client.get(chemin).json()["conteneurs"][0]
    corps = {"numero": fiche["numero"], "type": "40HC", "dechargement": il_y_a(15)}
    corps |= {"restitution": il_y_a(8), "expedition_id": fiche["expedition_id"]}
    route = f"{chemin}/conteneurs/{fiche['id']}?version={fiche['version']}"
    assert client.put(route, json=corps).status_code == 200
    rendue = par_libelle(client, chemin, "Restituer")
    assert rendue["id"] == due["id"]
    assert (rendue["faite_le"], Decimal(rendue["montant"])) == (il_y_a(8), Decimal(40))


def test_franchise_du_conteneur_prioritaire(connecter, conteneur):
    chemin = conteneur(franchise_jours=14)
    due = par_libelle(connecter(), chemin, "Restituer")
    assert (due["date_limite"], Decimal(due["montant"])) == (il_y_a(2), Decimal(80))


def test_franchise_sans_tarif(connecter, conteneur):
    client = connecter()
    assert par_libelle(client, conteneur(avec_tarif=False), "Restituer") is None
    due = par_libelle(client, conteneur(avec_tarif=False, franchise_jours=10), "Restituer")
    assert (due["date_limite"], due["montant"]) == (il_y_a(6), None)


def test_surestaries_et_detention_separees(connecter, dossier, tarif, conteneur):
    transporteur = dossier()["client"]["id"]
    for nature, franchise in (("surestaries", 5), ("detention", 3)):
        assert tarif(transporteur, nature=nature, franchise=franchise).status_code == 201
    client, chemin = connecter(), conteneur(avec_tarif=False, sortie=il_y_a(9))
    port, retour = (par_libelle(client, chemin, d) for d in ("Sortir", "Restituer"))
    # Au port du 1er au 7e jour : 2 jours dus. Dehors depuis 10 jours : 7 jours dus.
    assert (port["faite_le"], Decimal(port["montant"])) == (il_y_a(9), Decimal(80))
    assert (retour["date_limite"], Decimal(retour["montant"])) == (il_y_a(7), Decimal(360))


def test_tarif_controle(connecter, dossier, tarif):
    transporteur = dossier()["client"]["id"]
    assert tarif(transporteur).status_code == 201
    assert tarif(transporteur).json()["code"] == "deja_utilise"
    assert tarif(transporteur, tranches=[{"jours": 5, "montant": "4"}]).status_code == 422
    lecteur = connecter(Role.CONSULTATION)
    fiche = lecteur.get("tarifs-conteneurs").json()["elements"][0]
    effacer = f"tarifs-conteneurs/{fiche['id']}?version={fiche['version']}"
    assert lecteur.delete(effacer).status_code == 403


def test_pieces_a_reunir_avant_l_arrivee(connecter, dossier):
    client, cree = connecter(), dossier()
    chemin = f"dossiers/{cree['id']}"
    voyage = {"mode": "maritime", "arrivee_prevue": str(AUJOURDHUI + timedelta(days=4))}
    client.post(f"{chemin}/expeditions", json=voyage)
    due = par_libelle(client, chemin, "Réunir")
    assert (due["date_limite"], due["faite_le"]) == (voyage["arrivee_prevue"], None)
    for piece in client.get(f"{chemin}/documents").json()["pieces"]:
        if piece["obligatoire"] and piece["avant_depot"]:
            assert (
                deposer(
                    client, cree, {"type": piece["code"]}, octets=_pdf(piece["code"])
                ).status_code
                == 201
            )
    assert par_libelle(client, chemin, "Réunir")["faite_le"] == str(AUJOURDHUI)


def test_titre_domicilie(connecter, dossier):
    client, chemin = connecter(), f"dossiers/{dossier()['id']}"
    client.put(f"{chemin}/etapes/DOMICILIATION", json={"fait_le": il_y_a(10)})
    due = par_libelle(client, chemin, "Fin de validité du titre")
    attendu = ajouter_mois(AUJOURDHUI - timedelta(days=10), 6)
    assert (due["date_limite"], due["origine"]) == (str(attendu), "regle")
    client.delete(f"{chemin}/etapes/DOMICILIATION")
    assert par_libelle(client, chemin, "Fin de validité du titre") is None


def test_echeance_saisie(connecter, dossier, moteur):
    client, chemin = connecter(Role.AGENT), f"dossiers/{dossier()['id']}"
    equipe = client.get(f"{chemin}/equipe").json()
    corps = {
        "libelle": "Appeler",
        "date_limite": str(AUJOURDHUI),
        "responsable_id": equipe[0]["id"],
    }
    cree = client.post(f"{chemin}/echeances", json=corps)
    assert cree.status_code == 201, cree.text
    echeance = cree.json()[0]
    assert echeance["responsable"]["id"] == equipe[0]["id"]
    route = f"{chemin}/echeances/{echeance['id']}"
    futur = corps | {"faite_le": str(AUJOURDHUI + timedelta(days=1))}
    assert client.put(f"{route}?version=1", json=futur).json()["details"][0]["champ"] == "faite_le"
    assert (
        client.put(f"{route}?version=1", json=corps | {"faite_le": str(AUJOURDHUI)}).status_code
        == 200
    )
    assert client.put(f"{route}?version=1", json=corps).status_code == 409
    assert client.delete(f"{route}?version=2").status_code == 204
    assert echeances(client, chemin) == []


def test_responsable_hors_agence_refuse(connecter, dossier):
    etranger = connecter(Role.AGENT, "SFX").jetons["profil"]["id"]
    corps = {"libelle": "x", "date_limite": str(AUJOURDHUI), "responsable_id": etranger}
    reponse = connecter().post(f"dossiers/{dossier()['id']}/echeances", json=corps)
    assert reponse.json()["details"][0]["champ"] == "responsable_id"


def test_echeance_calculee_seulement_suivie(connecter, conteneur, moteur):
    client, chemin = connecter(), conteneur()
    due = par_libelle(client, chemin, "Restituer")
    route = f"{chemin}/echeances/{due['id']}"
    version = {"version": due["version"]}
    corps = {"libelle": "x", "date_limite": il_y_a(1)}
    assert client.put(route, params=version, json=corps).json()["code"] == "regle_metier"
    assert client.delete(route, params=version).json()["code"] == "regle_metier"
    moi = client.jetons["profil"]["id"]
    suivi = client.put(f"{route}/suivi", params=version, json={"responsable_id": moi})
    assert suivi.status_code == 200, suivi.text
    # Le responsable reste après un nouveau calcul.
    client.post(f"{chemin}/marchandises", json={"designation": "x", "quantite": "1", "valeur": "1"})
    assert par_libelle(client, chemin, "Restituer")["responsable"]["id"] == moi
    with moteur.connect() as connexion:
        requete = "SELECT count(*) FROM audit WHERE objet_type = 'echeance'"
        # Le calcul automatique n'encombre pas le journal : seul le suivi y figure.
        assert connexion.scalar(text(requete)) == 1


def test_liste_et_compte_limites_a_l_agence(connecter, conteneur):
    conteneur()
    client = connecter()
    page = client.get("echeances", params={"alertes": True}).json()
    assert [e["libelle"] for e in page["elements"]] == ["Restituer le conteneur MSCU6639870"]
    assert client.get("echeances", params={"q": "client test"}).json()["total"] == 1
    assert client.get("echeances", params={"q": "absent"}).json()["total"] == 0
    assert client.get("echeances", params={"a_moi": True}).json()["total"] == 0
    compte = client.get("echeances/compte").json()
    assert compte == {"depassees": 1, "proches": 0, "sans_responsable": 1}
    ailleurs = connecter(Role.AGENT, "SFX")
    assert ailleurs.get("echeances").json()["total"] == 0
    assert ailleurs.get("echeances/compte").json()["depassees"] == 0


def test_dossier_annule_sans_alerte(connecter, conteneur, moteur):
    chemin = conteneur()
    with moteur.begin() as connexion:
        connexion.execute(text("UPDATE dossier SET statut = 'annule'"))
    client = connecter()
    assert client.get("echeances").json()["total"] == 0
    assert len(echeances(client, chemin)) == 1


def test_recalcul_apres_changement_de_tarif(connecter, conteneur, moteur):
    client, chemin = connecter(), conteneur()
    with Session(moteur) as session:
        assert recalculer_perimes(session) == 0
    tarif = client.get("tarifs-conteneurs").json()["elements"][0]
    corps = {c: tarif[c] for c in ("nature", "debut", "devise", "tranches")}
    corps |= {"transporteur_id": tarif["transporteur"]["id"], "franchise": 10}
    route = f"tarifs-conteneurs/{tarif['id']}?version={tarif['version']}"
    assert client.put(route, json=corps).status_code == 200
    veille = Veille(moteur, 0)
    assert veille.passer() == 1
    assert veille.passer() == 0
    assert par_libelle(client, chemin, "Restituer")["date_limite"] == il_y_a(6)


def test_tableau_de_bord(connecter, conteneur, dossier_pret):  # noqa: F811
    conteneur()
    client = connecter()
    poste = Poste(client, dossier_pret())
    poste.appeler("POST", "/calculer")
    poste.valider()
    bord = client.get("tableau-de-bord").json()
    assert bord["statuts"]["ouvert"] + bord["statuts"]["en_cours"] == 2
    assert bord["ouverts_ce_mois"] == bord["mois"][-1]["imports"] == 2
    assert len(bord["mois"]) == 12
    assert bord["alertes"]["depassees"] == 1
    assert [(s["devise"], Decimal(s["montant"])) for s in bord["frais_conteneurs"]] == [
        ("USD", 520)
    ]
    assert bord["urgences"][0]["libelle"].startswith("Restituer")
    # Validé mais pas encore déposé : rien à compter dans les droits du mois.
    assert Decimal(bord["droits_du_mois"]) == 0
    vide = connecter(Role.AGENT, "SFX").get("tableau-de-bord").json()
    assert (vide["ouverts_ce_mois"], vide["urgences"]) == (0, [])


def test_arrivees_prochaines(connecter, dossier):
    client, chemin = connecter(), f"dossiers/{dossier()['id']}"
    for jours in (3, 30):
        prevue = str(AUJOURDHUI + timedelta(days=jours))
        client.post(f"{chemin}/expeditions", json={"mode": "maritime", "arrivee_prevue": prevue})
    arrivees = client.get("tableau-de-bord").json()["arrivees"]
    assert [a["date_prevue"] for a in arrivees] == [str(AUJOURDHUI + timedelta(days=3))]
    assert arrivees[0]["pieces_manquantes"] > 0
