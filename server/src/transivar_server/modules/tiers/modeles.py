"""Clients, fournisseurs et transporteurs, communs à toutes les agences."""

from sqlalchemy import Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from transivar_server.noyau.depot import Recherchable
from transivar_server.noyau.modeles import Base, EntiteSynchronisee
from transivar_server.noyau.securite import TexteChiffre


class Tiers(EntiteSynchronisee, Recherchable, Base):
    __tablename__ = "tiers"
    __table_args__ = (
        Index(
            "uq_tiers_matricule",
            "matricule_empreinte",
            unique=True,
            postgresql_where=text("supprime_le IS NULL"),
        ),
        Index("ix_tiers_raison_sociale", "raison_sociale"),
    )
    CHAMPS_RECHERCHE = ("raison_sociale", "ville", "code_douane", "email", "contact_nom")

    raison_sociale: Mapped[str] = mapped_column(String(160))
    est_client: Mapped[bool]
    est_fournisseur: Mapped[bool]
    est_transporteur: Mapped[bool]
    pays: Mapped[str] = mapped_column(String(2))
    matricule_fiscal: Mapped[str | None] = mapped_column(TexteChiffre("tiers.matricule"))
    # Permet l'unicité et la recherche exacte sans déchiffrer.
    matricule_empreinte: Mapped[str | None] = mapped_column(String(64), info={"secret": True})
    assujetti_tva: Mapped[bool]
    code_douane: Mapped[str | None] = mapped_column(String(60))
    rib: Mapped[str | None] = mapped_column(TexteChiffre("tiers.rib"))
    adresse: Mapped[str | None] = mapped_column(String(160))
    code_postal: Mapped[str | None] = mapped_column(String(60))
    ville: Mapped[str | None] = mapped_column(String(160))
    telephone: Mapped[str | None] = mapped_column(String(60))
    email: Mapped[str | None] = mapped_column(String(160))
    contact_nom: Mapped[str | None] = mapped_column(String(160))
    contact_telephone: Mapped[str | None] = mapped_column(String(60))
    contact_email: Mapped[str | None] = mapped_column(String(160))
    notes: Mapped[str | None]
