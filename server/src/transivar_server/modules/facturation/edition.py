"""Facture et avoir en PDF, avec les mentions de l'émetteur et du client."""

from decimal import Decimal

from transivar_shared.facturation import (
    DEVISE,
    Categorie,
    FactureLecture,
    GenrePiece,
    LigneFacture,
    Partie,
)

from transivar_server.modules.facturation.lettres import dinars
from transivar_server.modules.rapports import pdf
from transivar_server.modules.rapports.modele import (
    Cadre,
    Colonne,
    Genre,
    Rapport,
    Tableau,
    Valeur,
    en_texte,
    sans_zeros,
)

N = Genre.NOMBRE


def _taux(taux: Decimal) -> str:
    return f"{sans_zeros(taux)} %"


def _cadre(titre: str, partie: Partie) -> Cadre:
    ville = " ".join(p for p in (partie.code_postal, partie.ville) if p)
    lignes = [
        partie.adresse,
        ville,
        f"Matricule fiscal : {partie.matricule_fiscal}" if partie.matricule_fiscal else None,
        f"Téléphone : {partie.telephone}" if partie.telephone else None,
        partie.email,
    ]
    return Cadre(titre, partie.raison_sociale, [ligne for ligne in lignes if ligne])


def _tableau(facture: FactureLecture, categorie: Categorie) -> Tableau | None:
    lignes: list[LigneFacture] = [x for x in facture.lignes if x.categorie is categorie]
    if not lignes:
        return None
    if categorie is Categorie.DEBOURS:
        return Tableau(
            [
                Colonne("Désignation", 3.6),
                Colonne("Justificatif", 1.6),
                Colonne(f"Montant ({DEVISE})", 1.2, N),
            ],
            [[x.libelle, x.reference, x.montant_ht] for x in lignes],
            "Débours avancés pour votre compte, sans TVA",
        )
    return Tableau(
        [
            Colonne("Désignation", 3),
            Colonne("Quantité", 0.8, N),
            Colonne("Prix unitaire HT", 1.2, N),
            Colonne("TVA", 0.7, N),
            Colonne(f"Montant HT ({DEVISE})", 1.4, N),
        ],
        [
            [x.libelle, sans_zeros(x.quantite), x.prix_unitaire, _taux(x.taux_tva), x.montant_ht]
            for x in lignes
        ],
        "Honoraires et prestations",
    )


def _totaux(facture: FactureLecture) -> list[tuple[str, Valeur]]:
    t = facture.totaux
    lignes: list[tuple[str, Valeur]] = []
    if t.debours:
        lignes.append(("Débours", t.debours))
    if t.honoraires:
        lignes.append(("Honoraires hors taxes", t.honoraires))
    for taxe in t.taxes:
        base = en_texte(taxe.base)
        lignes.append((f"TVA {_taux(taxe.taux)} sur {base}", taxe.montant))
    if t.timbre:
        lignes.append(("Droit de timbre", t.timbre))
    fin = "Total de l'avoir" if facture.genre is GenrePiece.AVOIR else "Total à payer"
    return [*lignes, (f"{fin} ({DEVISE})", t.total)]


def composer(facture: FactureLecture, pied: str | None) -> bytes:
    """L'état des paiements n'y figure pas : le document reste le même à chaque édition."""
    avoir = facture.genre is GenrePiece.AVOIR
    criteres = [
        ("Date d'émission", f"{facture.date_emission:%d/%m/%Y}"),
        ("Échéance", f"{facture.echeance:%d/%m/%Y}" if facture.echeance else ""),
        ("Facture corrigée", facture.origine_numero or ""),
        ("Motif", facture.motif or ""),
        ("Dossier", facture.dossier_numero),
    ]
    objet = "Arrêté le présent avoir" if avoir else "Arrêtée la présente facture"
    e = facture.emetteur
    banque = " ".join(p for p in (e.banque, f"RIB {e.rib}" if e.rib else None) if p)
    notes = [
        f"{objet} à la somme de {dinars(facture.total)}.",
        facture.mention or "",
        f"Règlement : {banque}" if banque and not avoir else "",
        pied or "",
    ]
    tableaux = [_tableau(facture, c) for c in Categorie]
    rapport = Rapport(
        f"{facture.genre.libelle} {facture.numero}",
        [c for c in criteres if c[1]],
        [t for t in tableaux if t],
        _totaux(facture),
        [note for note in notes if note],
        [_cadre("Émetteur", e), _cadre("Client", facture.destinataire)],
    )
    emission = f"{'Émis' if avoir else 'Émise'} le {facture.date_emission:%d/%m/%Y}"
    return pdf.composer(
        rapport,
        facture.auteur,
        paysage=False,
        marque=e.raison_sociale,
        bas=f"{emission} par {facture.auteur}",
    )
