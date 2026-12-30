"""Deux documents fictifs dans le dossier d'import : les autres pièces manquent."""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session
from transivar_shared.documents import DocumentSaisie
from transivar_shared.dossiers import Sens

from transivar_server.modules.documents.modeles import Document
from transivar_server.modules.documents.service import deposer, renseigner
from transivar_server.modules.dossiers.modeles import Dossier

FACTURE = (
    "COMMERCIAL INVOICE No. INV-DEMO-118",
    "Document fictif créé par Transivar",
    "Seller: Ningbo Textile Demo Co.",
    "Invoice date: {jour}",
    "Your reference: CMD-DEMO-118",
    "Incoterms 2020: FOB Ningbo    Currency: USD",
    "Tissu de coton, écru    5208.11.00    8 200 KG    31 160,00",
    "Fil de polyester texturé    5402.33.00    900 KG    2 970,00",
    "Total amount: 34 130,00 USD",
)
CONNAISSEMENT = (
    "BILL OF LADING No. DEMOBL0001",
    "Document fictif créé par Transivar",
    "Vessel: Navire Démo    Voyage: 014W",
    "Port of loading: Ningbo",
    "Port of discharge: Radès",
    "CSQU3054383    40'HC    Seal no: DEMO-7781",
    "MSCU6639870    20'DV    Seal no: DEMO-7782",
    "Number of packages: 455",
)


def _pdf(*lignes: str) -> bytes:
    """PDF d'une page, sans dépendance supplémentaire."""
    propres = [ligne.replace("(", r"\(").replace(")", r"\)") for ligne in lignes]
    suite = " ".join(f"({ligne}) Tj T*" for ligne in propres)
    contenu = f"BT /F1 13 Tf 26 TL 60 770 Td {suite} ET".encode("latin-1")
    objets = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(contenu), contenu),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    sortie, positions = b"%PDF-1.4\n", []
    for i, objet in enumerate(objets, start=1):
        positions.append(len(sortie))
        sortie += b"%d 0 obj\n%s\nendobj\n" % (i, objet)
    table = b"".join(b"%010d 00000 n \n" % p for p in positions)
    fin = b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % len(sortie)
    return sortie + b"xref\n0 6\n0000000000 65535 f \n" + table + fin


def creer_documents(session: Session) -> int:
    dossier = session.scalar(
        select(Dossier).where(Dossier.sens == Sens.IMPORT).order_by(Dossier.cree_le).limit(1)
    )
    if dossier is None or session.scalar(select(Document.id).limit(1)):
        return 0
    jour = (date.today() - timedelta(days=40)).strftime("%d/%m/%Y")
    for type_, reference, lignes in (
        ("FACTURE_COMMERCIALE", "INV-DEMO-118", FACTURE),
        ("CONNAISSEMENT", "DEMOBL0001", CONNAISSEMENT),
    ):
        document = Document()
        renseigner(session, document, DocumentSaisie(type=type_, reference=reference))
        octets = _pdf(*(ligne.format(jour=jour) for ligne in lignes))
        deposer(session, dossier, document, f"{reference}.pdf", octets)
    return 2
