"""Base des modèles et colonnes communes à tous les enregistrements métier."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Enum, MetaData
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column


def maintenant() -> datetime:
    return datetime.now(UTC)


def colonne_enum(enumeration: type[StrEnum]) -> Enum:
    """Enregistre la valeur en texte : ajouter un cas ne modifie pas la table."""
    return Enum(
        enumeration,
        native_enum=False,
        length=40,
        values_callable=lambda e: [membre.value for membre in e],
    )


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {datetime: DateTime(timezone=True)}  # noqa: RUF012


class PieceComptable:
    """Rattachée à un dossier sans changer son exploitation.

    Elle ne relance ni ses échéances, ni l'envoi du dossier aux postes.
    """


class EntiteSynchronisee:
    """Colonnes nécessaires au travail hors ligne et à la gestion des conflits.

    - ``id`` peut être créé sur le poste, sans connexion.
    - ``version`` augmente à chaque écriture ; une écriture partie d'une version
      dépassée lève ``StaleDataError``, renvoyée au poste comme un conflit.
    - ``supprime_le`` marque la suppression pour que les autres postes l'apprennent.
    """

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    version: Mapped[int]
    cree_le: Mapped[datetime] = mapped_column(default=maintenant)
    modifie_le: Mapped[datetime] = mapped_column(default=maintenant, onupdate=maintenant)
    supprime_le: Mapped[datetime | None]

    @property
    def audite(self) -> bool:
        """Faux pour ce que le serveur calcule seul : ses écritures ne vont pas au journal."""
        return True

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:
        return {"version_id_col": cls.version}
