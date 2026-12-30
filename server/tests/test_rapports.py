import io
from datetime import date
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.orm import Session
from test_declarations import JOUR, Dossier, dossier_pret  # noqa: F401
from test_echeances import conteneur, tarif  # noqa: F401
from transivar_server.modules.declarations.modeles import Declaration, Historique
from transivar_server.modules.rapports import listes, pdf, routes, tableur
from transivar_server.modules.rapports.modele import Colonne, Genre, Rapport, Tableau, en_texte
from transivar_shared.acces import Role
from transivar_shared.declarations import StatutDeclaration
from transivar_shared.echeances import Format


def lire_pdf(octets):
    lecteur = PdfReader(io.BytesIO(octets))
    return lecteur, "\n".join(p.extract_text() for p in lecteur.pages).replace("\xa0", " ")


def lignes(octets, feuille=0):
    return [list(r) for r in load_workbook(io.BytesIO(octets)).worksheets[feuille].values]


@pytest.fixture
def depose(connecter, dossier_pret, moteur):  # noqa: F811
    """Déclaration calculée et validée, marquée déposée aujourd'hui."""

    def creer():
        declaration = Dossier(connecter(), dossier_pret())
        declaration.appeler("POST", "/calculer")
        assert declaration.valider().status_code == 200
        with Session(moteur) as session:
            objet = session.get(Declaration, declaration.etat["id"])
            objet.statut = StatutDeclaration.DEPOSEE
            depot = Historique(
                declaration_id=objet.id,
                statut=StatutDeclaration.DEPOSEE,
                date_effet=date.today(),
                auteur="test",
            )
            session.add(depot)
            session.commit()
        return declaration

    return creer


def test_nombres_en_francais():
    assert en_texte(Decimal("1234567.500")) == "1\xa0234\xa0567,500"
    assert en_texte(date(2026, 3, 1)) == "01/03/2026"


def test_pdf_pagine_et_echappe():
    colonnes = [Colonne("Désignation", 3), Colonne("Montant", 1, Genre.NOMBRE)]
    contenu = [[f"<b>Œuvre n° {i} & Cie", Decimal(i)] for i in range(120)]
    rapport = Rapport("Été à Sfax", [("Client", "<para>")], [Tableau(colonnes, contenu)])
    lecteur, texte = lire_pdf(pdf.composer(rapport, "Zoé"))
    pages = len(lecteur.pages)
    assert pages > 2
    for attendu in ("Transivar", "Été à Sfax", "<b>Œuvre n° 7 & Cie", "<para>", "par Zoé"):
        assert attendu in texte
    assert f"Page {pages} sur {pages}" in texte
    # L'en-tête du tableau est repris sur chaque page.
    assert texte.count("Désignation") == pages


def test_excel_garde_les_types_et_neutralise_les_formules():
    colonnes = [Colonne("Nom"), Colonne("Date", 1, Genre.DATE), Colonne("Total", 1, Genre.NOMBRE)]
    ligne = ["=1+1", date(2026, 3, 1), Decimal("12.5")]
    octets = tableur.composer(Rapport("Essai", [], [Tableau(colonnes, [ligne])]), "Zoé")
    feuille = load_workbook(io.BytesIO(octets)).worksheets[0]
    assert feuille["A2"].data_type == "s"
    assert feuille["B2"].is_date
    assert feuille["C2"].value == 12.5


@pytest.mark.parametrize("nom", ["dossiers", "echeances", "droits", "conteneurs"])
def test_chaque_rapport_dans_les_deux_formats(connecter, conteneur, depose, nom):  # noqa: F811
    conteneur()
    depose()
    client = connecter(Role.AGENT)
    reponse = client.get(f"rapports/{nom}")
    assert reponse.headers["content-type"] == "application/pdf"
    _, texte = lire_pdf(reponse.content)
    assert "Client test" in texte
    classeur = client.get(f"rapports/{nom}", params={"format": "xlsx"})
    assert f"Transivar-{nom}" in classeur.headers["content-disposition"]
    assert "Client test" in str(lignes(classeur.content))


def test_droits_et_periode(connecter, depose):
    depose()
    client = connecter()
    parametres = {"format": "xlsx", "du": JOUR, "au": JOUR}
    entete, ligne = lignes(client.get("rapports/droits", params=parametres).content)
    assert entete[-1] == "Droits et taxes (TND)"
    assert ligne[-2:] == [1000, 455.548]
    synthese = dict(
        r[:2] for r in lignes(client.get("rapports/droits", params=parametres).content, 1)
    )
    assert synthese["Total des droits et taxes (TND)"] == 455.548
    parametres |= {"du": "2020-01-01", "au": "2020-12-31"}
    assert len(lignes(client.get("rapports/droits", params=parametres).content)) == 1
    assert Decimal(client.get("tableau-de-bord").json()["droits_du_mois"]) == Decimal("455.548")


def test_conteneurs_et_agence(connecter, conteneur):  # noqa: F811
    conteneur()
    parametres = {"format": "xlsx"}
    _, ligne = lignes(connecter().get("rapports/conteneurs", params=parametres).content)
    assert ligne[-3:] == [9, 520, "USD"]
    ailleurs = connecter(Role.AGENT, "SFX")
    for nom in ("dossiers", "echeances", "droits", "conteneurs"):
        contenu = ailleurs.get(f"rapports/{nom}", params=parametres).content
        assert len(lignes(contenu)) == 1


def test_refus(connecter, dossier, monkeypatch):
    client = connecter()
    inverse = client.get("rapports/dossiers", params={"du": "2026-02-01", "au": "2026-01-01"})
    assert inverse.json()["details"][0]["champ"] == "au"
    monkeypatch.setitem(routes.MAXIMUMS, Format.PDF, 1)
    dossier()
    assert client.get("rapports/dossiers").status_code == 200
    dossier()
    assert client.get("rapports/dossiers").json()["code"] == "regle_metier"


def test_fiche_et_detail(connecter, conteneur, depose, moteur):  # noqa: F811
    client = connecter()
    _, texte = lire_pdf(client.get(f"{conteneur()}/fiche").content)
    for attendu in ("MSCU6639870", "Restituer le conteneur", "520,000", "Pièce manquante"):
        assert attendu in texte
    declaration = depose()
    route = f"{declaration.chemin}/declarations/{declaration.etat['id']}/detail"
    _, texte = lire_pdf(client.get(route).content)
    assert "455,548" in texte
    assert "provisoire" not in texte
    assert connecter(Role.AGENT, "SFX").get(route).status_code == 404
    with moteur.connect() as connexion:
        requete = text("SELECT objet_type FROM audit WHERE action = 'export' ORDER BY id")
        assert list(connexion.scalars(requete)) == ["dossier", "declaration"]


def test_estimation_annoncee():
    assert "Seule la facture du transporteur fait foi" in listes.ESTIMATION
