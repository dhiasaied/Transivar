"""Dossiers de transit et leur contenu."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import Column, ForeignKey, Index, Numeric, String, Table, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from transivar_shared.dossiers import Incoterm, Mode, Sens, StatutDossier, TypeConteneur

from transivar_server.modules.agences.modeles import Agence
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.depot import Recherchable
from transivar_server.noyau.modeles import Base, EntiteSynchronisee, colonne_enum, maintenant

MONTANT = Numeric(18, 3)
POIDS = Numeric(14, 3)


class Compteur(Base):
    """Dernier numéro attribué pour chaque série, par exemple « TUN-IMP-2026 »."""

    __tablename__ = "compteur"

    serie: Mapped[str] = mapped_column(String(40), primary_key=True)
    valeur: Mapped[int]


conteneur_marchandise = Table(
    "conteneur_marchandise",
    Base.metadata,
    Column("conteneur_id", ForeignKey("conteneur.id"), primary_key=True),
    Column("marchandise_id", ForeignKey("marchandise.id"), primary_key=True, index=True),
)


class Marchandise(EntiteSynchronisee, Base):
    __tablename__ = "marchandise"

    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"), index=True)
    designation: Mapped[str] = mapped_column(String(160))
    code_ngp: Mapped[str | None] = mapped_column(String(11))
    origine: Mapped[str | None] = mapped_column(String(2))
    quantite: Mapped[Decimal] = mapped_column(MONTANT)
    unite: Mapped[str] = mapped_column(String(60))
    colis: Mapped[int | None]
    poids_brut: Mapped[Decimal | None] = mapped_column(POIDS)
    poids_net: Mapped[Decimal | None] = mapped_column(POIDS)
    valeur: Mapped[Decimal] = mapped_column(MONTANT)
    controle_technique: Mapped[bool]
    autorisation_importation: Mapped[bool]
    dangereuse: Mapped[bool]

    liste_conteneurs: Mapped[list["Conteneur"]] = relationship(
        secondary=conteneur_marchandise, lazy="selectin", back_populates="marchandises"
    )

    @property
    def conteneurs(self) -> list[UUID]:
        return [c.id for c in self.liste_conteneurs]


class Expedition(EntiteSynchronisee, Base):
    __tablename__ = "expedition"

    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"), index=True)
    mode: Mapped[Mode] = mapped_column(colonne_enum(Mode))
    transporteur_id: Mapped[UUID | None] = mapped_column(ForeignKey("tiers.id"), index=True)
    titre: Mapped[str | None] = mapped_column(String(60), index=True)
    moyen: Mapped[str | None] = mapped_column(String(160))
    voyage: Mapped[str | None] = mapped_column(String(60))
    lieu_depart: Mapped[str | None] = mapped_column(String(160))
    lieu_arrivee: Mapped[str | None] = mapped_column(String(160))
    depart_prevu: Mapped[date | None]
    depart_reel: Mapped[date | None]
    arrivee_prevue: Mapped[date | None]
    arrivee_reelle: Mapped[date | None]

    transporteur: Mapped[Tiers | None] = relationship(lazy="selectin")


class Conteneur(EntiteSynchronisee, Base):
    __tablename__ = "conteneur"
    __table_args__ = (
        Index(
            "uq_conteneur_dossier_numero",
            "dossier_id",
            "numero",
            unique=True,
            postgresql_where=text("supprime_le IS NULL"),
        ),
        Index("ix_conteneur_numero", "numero"),
    )

    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"))
    numero: Mapped[str] = mapped_column(String(11))
    type: Mapped[TypeConteneur] = mapped_column(colonne_enum(TypeConteneur))
    expedition_id: Mapped[UUID | None] = mapped_column(ForeignKey("expedition.id"), index=True)
    plomb: Mapped[str | None] = mapped_column(String(60))
    franchise_jours: Mapped[int | None]
    dechargement: Mapped[date | None]
    sortie: Mapped[date | None]
    restitution: Mapped[date | None]

    marchandises: Mapped[list[Marchandise]] = relationship(
        secondary=conteneur_marchandise, back_populates="liste_conteneurs"
    )


class Evenement(Base):
    """Fil du dossier, lisible par l'utilisateur. L'audit garde le détail technique."""

    __tablename__ = "dossier_evenement"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"), index=True)
    date: Mapped[datetime] = mapped_column(default=maintenant)
    auteur: Mapped[str] = mapped_column(String(160))
    texte: Mapped[str]


class Dossier(EntiteSynchronisee, Recherchable, Base):
    __tablename__ = "dossier"
    __table_args__ = (Index("ix_dossier_agence_date", "agence_id", "cree_le"),)
    CHAMPS_RECHERCHE = ("numero", "reference_client")

    numero: Mapped[str] = mapped_column(String(40), unique=True)
    agence_id: Mapped[UUID] = mapped_column(ForeignKey("agence.id"))
    sens: Mapped[Sens] = mapped_column(colonne_enum(Sens))
    mode: Mapped[Mode] = mapped_column(colonne_enum(Mode))
    statut: Mapped[StatutDossier] = mapped_column(
        colonne_enum(StatutDossier), default=StatutDossier.OUVERT, index=True
    )
    client_id: Mapped[UUID] = mapped_column(ForeignKey("tiers.id"), index=True)
    correspondant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tiers.id"), index=True)
    incoterm: Mapped[Incoterm | None] = mapped_column(colonne_enum(Incoterm))
    devise: Mapped[str] = mapped_column(String(3))
    reference_client: Mapped[str | None] = mapped_column(String(60))
    observations: Mapped[str | None]

    agence: Mapped[Agence] = relationship(lazy="selectin")
    client: Mapped[Tiers] = relationship(foreign_keys=[client_id], lazy="selectin")
    correspondant: Mapped[Tiers | None] = relationship(foreign_keys=[correspondant_id])
    marchandises: Mapped[list[Marchandise]] = relationship(
        primaryjoin="and_(Dossier.id == Marchandise.dossier_id, Marchandise.supprime_le.is_(None))",
        order_by=(Marchandise.cree_le, Marchandise.id),
        viewonly=True,
    )
    expeditions: Mapped[list[Expedition]] = relationship(
        primaryjoin="and_(Dossier.id == Expedition.dossier_id, Expedition.supprime_le.is_(None))",
        order_by=(Expedition.cree_le, Expedition.id),
        viewonly=True,
    )
    conteneurs: Mapped[list[Conteneur]] = relationship(
        primaryjoin="and_(Dossier.id == Conteneur.dossier_id, Conteneur.supprime_le.is_(None))",
        order_by=(Conteneur.cree_le, Conteneur.id),
        viewonly=True,
    )
    evenements: Mapped[list[Evenement]] = relationship(
        order_by=Evenement.date.desc(), viewonly=True
    )

    @property
    def agence_code(self) -> str:
        return self.agence.code
