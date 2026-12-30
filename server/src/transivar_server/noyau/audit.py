"""Journal d'audit : ajout seul, chaque ligne étant liée à la précédente."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, Identity, String, event, insert, inspect, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, UOWTransaction, mapped_column

from transivar_server.noyau.modeles import Base, EntiteSynchronisee, maintenant
from transivar_server.noyau.securite import TexteChiffre, empreinte

VERROU_AUDIT = 7_246_002
TECHNIQUES = {"version", "cree_le", "modifie_le", "recherche"}
MASQUE = "(masqué)"


class Audit(Base):
    __tablename__ = "audit"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    date: Mapped[datetime] = mapped_column(index=True)
    auteur_id: Mapped[UUID | None] = mapped_column(index=True)
    auteur: Mapped[str] = mapped_column(String(160))
    poste: Mapped[str | None] = mapped_column(String(80))
    suivi: Mapped[str | None] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(40))
    objet_type: Mapped[str] = mapped_column(String(40))
    objet_id: Mapped[UUID | None] = mapped_column(index=True)
    avant: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    apres: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    empreinte: Mapped[str] = mapped_column(String(64))


@dataclass(frozen=True)
class Auteur:
    nom: str = "Système"
    id: UUID | None = None
    poste: str | None = None
    suivi: str | None = None


def _simplifier(valeur: Any) -> Any:
    if isinstance(valeur, Enum):
        return valeur.value
    if isinstance(valeur, datetime | date):
        return valeur.isoformat()
    if isinstance(valeur, UUID | Decimal):
        return str(valeur)
    if isinstance(valeur, dict):
        return {str(k): _simplifier(v) for k, v in valeur.items()}
    if isinstance(valeur, list | tuple | set | frozenset):
        return [_simplifier(v) for v in valeur]
    return valeur


def noter(
    session: Session,
    action: str,
    objet_type: str,
    objet_id: UUID | None = None,
    avant: dict[str, Any] | None = None,
    apres: dict[str, Any] | None = None,
) -> None:
    """Prépare une ligne, écrite avec la transaction en cours et jamais sans elle."""
    session.info.setdefault("audit", []).append(
        {
            "action": action,
            "objet_type": objet_type,
            "objet_id": objet_id,
            "avant": _simplifier(avant),
            "apres": _simplifier(apres),
        }
    )


def nom_table(objet: EntiteSynchronisee) -> str:
    return str(inspect(objet).mapper.local_table.name)


def _valeurs(objet: EntiteSynchronisee, creation: bool) -> tuple[dict[str, Any], dict[str, Any]]:
    avant, apres = {}, {}
    etat = inspect(objet)
    for attribut in etat.mapper.column_attrs:
        colonne = attribut.columns[0]
        if attribut.key in TECHNIQUES:
            continue
        historique = etat.attrs[attribut.key].history
        ancienne = historique.deleted[0] if historique.deleted else None
        nouvelle = getattr(objet, attribut.key)
        if (creation and nouvelle is None) or (not creation and not historique.has_changes()):
            continue
        if isinstance(colonne.type, TexteChiffre) or colonne.info.get("secret"):
            ancienne, nouvelle = ancienne and MASQUE, nouvelle and MASQUE
        avant[attribut.key], apres[attribut.key] = ancienne, nouvelle
    return avant, apres


@event.listens_for(Session, "after_flush")
def _relever(session: Session, _contexte: UOWTransaction) -> None:
    for objet in session.new:
        if isinstance(objet, EntiteSynchronisee) and objet.audite:
            apres = _valeurs(objet, creation=True)[1]
            noter(session, "creation", nom_table(objet), objet.id, None, apres)
    for objet in session.dirty:
        if isinstance(objet, EntiteSynchronisee) and objet.audite:
            avant, apres = _valeurs(objet, creation=False)
            if apres:
                supprime = apres.get("supprime_le") is not None
                action = "suppression" if supprime else "modification"
                noter(session, action, nom_table(objet), objet.id, avant, apres)


def _calculer(precedente: str, ligne: dict[str, Any]) -> str:
    contenu = {
        "date": ligne["date"].astimezone(UTC).isoformat(),
        "auteur_id": ligne["auteur_id"] and str(ligne["auteur_id"]),
        "objet_id": ligne["objet_id"] and str(ligne["objet_id"]),
        **{
            c: ligne[c]
            for c in ("auteur", "poste", "suivi", "action", "objet_type", "avant", "apres")
        },
    }
    texte = json.dumps(contenu, sort_keys=True, ensure_ascii=False)
    return empreinte(precedente + texte, "audit")


@event.listens_for(Session, "before_commit")
def _ecrire(session: Session) -> None:
    session.flush()
    lignes = session.info.pop("audit", [])
    if not lignes:
        return
    auteur: Auteur = session.info.get("auteur", Auteur())
    # Pris juste avant la validation : les écritures métier ne s'attendent pas entre elles.
    session.execute(text("SELECT pg_advisory_xact_lock(:v)"), {"v": VERROU_AUDIT})
    precedente = session.scalar(select(Audit.empreinte).order_by(Audit.id.desc()).limit(1)) or ""
    for ligne in lignes:
        ligne |= {
            "date": maintenant(),
            "auteur": auteur.nom,
            "auteur_id": auteur.id,
            "poste": auteur.poste,
            "suivi": auteur.suivi,
        }
        precedente = ligne["empreinte"] = _calculer(precedente, ligne)
        session.execute(insert(Audit).values(**ligne))


@event.listens_for(Session, "after_rollback")
def _oublier(session: Session) -> None:
    session.info.pop("audit", None)


def verifier_chaine(session: Session) -> tuple[int, int | None]:
    """Relit tout le journal : nombre de lignes, puis première anomalie éventuelle."""
    precedente, nombre = "", 0
    lignes: Iterator[Any] = session.execute(
        select(Audit.__table__).order_by(Audit.id).execution_options(yield_per=1000)
    ).mappings()
    for ligne in lignes:
        nombre += 1
        if _calculer(precedente, dict(ligne)) != ligne["empreinte"]:
            return nombre, ligne["id"]
        precedente = ligne["empreinte"]
    return nombre, None
