"""Dernière évaluation du risque de chaque dossier."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from transivar_shared.risques import CodeFacteur

from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.noyau.modeles import Base, colonne_enum, maintenant


class FacteurRisque(Base):
    __tablename__ = "facteur_risque"
    __table_args__ = (
        # Un point sans explication ou sans conseil ne peut pas être enregistré.
        CheckConstraint("poids BETWEEN 1 AND 100", name="poids"),
        CheckConstraint("btrim(cause) <> '' AND btrim(action) <> ''", name="explique"),
    )

    dossier_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_risque.dossier_id", ondelete="CASCADE"), primary_key=True
    )
    code: Mapped[CodeFacteur] = mapped_column(colonne_enum(CodeFacteur), primary_key=True)
    poids: Mapped[int]
    cause: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)


class EvaluationRisque(Base):
    __tablename__ = "evaluation_risque"
    __table_args__ = (
        CheckConstraint("score BETWEEN 0 AND 100", name="score"),
        Index("ix_evaluation_risque_score", "score", postgresql_where="score > 0"),
    )

    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"), primary_key=True)
    score: Mapped[int]
    # Change seulement avec le résultat : un calcul identique ne réveille pas les postes.
    modifie_le: Mapped[datetime] = mapped_column(default=maintenant)

    dossier: Mapped[Dossier] = relationship(viewonly=True)
    facteurs: Mapped[list[FacteurRisque]] = relationship(
        order_by=(FacteurRisque.poids.desc(), FacteurRisque.code),
        cascade="all, delete-orphan",
        lazy="selectin",
    )
