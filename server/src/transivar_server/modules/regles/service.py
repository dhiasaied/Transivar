"""Choix, modification et publication des règles."""

import json
from datetime import date
from importlib.resources import files
from typing import Any
from uuid import UUID

from sqlalchemy import event, func, select
from sqlalchemy.orm import Session, UOWTransaction
from transivar_shared.dossiers import Mode
from transivar_shared.regles import (
    Condition,
    ContenuRegles,
    DuplicationJeu,
    JeuSaisie,
    Situation,
)

from transivar_server.config import lire_configuration
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.regles.modeles import JeuRegles
from transivar_server.noyau.audit import noter
from transivar_server.noyau.depot import champ_refuse, refus
from transivar_server.noyau.modeles import maintenant

# Règles déjà cherchées par la transaction, dans ``Session.info``.
APPLICABLES = "regles_applicables"


def installer_regles(session: Session) -> int:
    """Ajoute les règles de départ des pays qui n'en ont pas encore."""
    ajouts = 0
    for fichier in files("transivar_server.modules.regles.donnees").iterdir():
        if not fichier.name.endswith(".json"):
            continue
        donnees = json.loads(fichier.read_text(encoding="utf-8"))
        if session.scalar(select(JeuRegles.id).where(JeuRegles.pays == donnees["pays"]).limit(1)):
            _completer(session, donnees)
            continue
        contenu = ContenuRegles.model_validate(donnees["contenu"])
        session.add(
            JeuRegles(
                pays=donnees["pays"],
                numero=1,
                libelle=donnees["libelle"],
                debut=date.fromisoformat(donnees["debut"]),
                publie_le=maintenant(),
                contenu=contenu.model_dump(mode="json"),
            )
        )
        ajouts += 1
    return ajouts


def _completer(session: Session, donnees: dict[str, Any]) -> None:
    """Ajoute les délais de départ aux versions créées avant l'existence des délais."""
    for jeu in session.scalars(select(JeuRegles).where(JeuRegles.pays == donnees["pays"])):
        if "delais" in jeu.contenu:
            continue
        codes = {r["code"] for liste in ("etapes", "exigences") for r in jeu.contenu[liste]}
        delais = [
            d
            for d in donnees["contenu"]["delais"]
            if {d.get("depart_code"), d.get("fin_code")} - {None} <= codes
        ]
        contenu = ContenuRegles.model_validate(jeu.contenu | {"delais": delais})
        jeu.contenu = contenu.model_dump(mode="json")


_PUBLIES: dict[tuple[UUID, int], ContenuRegles] = {}


def lire_contenu(jeu: JeuRegles) -> ContenuRegles:
    if jeu.publie_le is None:
        return ContenuRegles.model_validate(jeu.contenu)
    # Une version publiée ne change plus : elle n'est analysée qu'une fois.
    cle = (jeu.id, jeu.version)
    if cle not in _PUBLIES:
        _PUBLIES[cle] = ContenuRegles.model_validate(jeu.contenu)
    return _PUBLIES[cle]


def jeu_applicable(session: Session, jour: date | None = None) -> JeuRegles | None:
    """Dernière version publiée, en vigueur à la date donnée."""
    cle = (lire_configuration().pays, jour or date.today())
    # Une liste de dossiers la demande des dizaines de fois dans la même transaction.
    connus = session.info.setdefault(APPLICABLES, {})
    if cle not in connus:
        connus[cle] = session.scalar(
            select(JeuRegles)
            .where(
                JeuRegles.pays == cle[0],
                JeuRegles.supprime_le.is_(None),
                JeuRegles.publie_le.is_not(None),
                JeuRegles.debut <= cle[1],
            )
            .order_by(JeuRegles.debut.desc(), JeuRegles.numero.desc())
            .limit(1)
        )
    jeu: JeuRegles | None = connus[cle]
    return jeu


def _oublier(session: Session, *_: object) -> None:
    session.info.pop(APPLICABLES, None)


def _oublier_si_modifie(session: Session, _: UOWTransaction) -> None:
    if any(isinstance(o, JeuRegles) for o in [*session.new, *session.dirty, *session.deleted]):
        _oublier(session)


event.listen(Session, "after_flush", _oublier_si_modifie)
event.listen(Session, "after_commit", _oublier)
event.listen(Session, "after_soft_rollback", _oublier)


def contenu_applicable(session: Session, jour: date | None = None) -> ContenuRegles:
    jeu = jeu_applicable(session, jour)
    return lire_contenu(jeu) if jeu else ContenuRegles()


def dupliquer(session: Session, origine: JeuRegles, donnees: DuplicationJeu) -> JeuRegles:
    dernier = session.scalar(
        select(func.max(JeuRegles.numero)).where(JeuRegles.pays == origine.pays)
    )
    brouillon = JeuRegles(
        pays=origine.pays,
        numero=(dernier or 0) + 1,
        libelle=donnees.libelle,
        debut=donnees.debut,
        contenu=origine.contenu,
    )
    session.add(brouillon)
    session.flush()
    return brouillon


def exiger_brouillon(jeu: JeuRegles) -> None:
    if jeu.publie_le:
        raise refus("Une version publiée ne change plus : créez une nouvelle version.")


def modifier(session: Session, jeu: JeuRegles, donnees: JeuSaisie) -> None:
    exiger_brouillon(jeu)
    jeu.libelle, jeu.debut = donnees.libelle, donnees.debut
    jeu.contenu = donnees.contenu.model_dump(mode="json")
    session.flush()


def publier(session: Session, jeu: JeuRegles) -> None:
    exiger_brouillon(jeu)
    precedent = session.scalar(
        select(func.max(JeuRegles.debut)).where(
            JeuRegles.pays == jeu.pays,
            JeuRegles.publie_le.is_not(None),
            JeuRegles.supprime_le.is_(None),
        )
    )
    if precedent and jeu.debut < precedent:
        raise champ_refuse(
            "debut", f"La version précédente commence le {precedent:%d/%m/%Y} : choisissez après."
        )
    jeu.publie_le = maintenant()
    noter(session, "publication", "jeu_regles", jeu.id, apres={"numero": jeu.numero})
    session.flush()


def situer(dossier: Dossier) -> Situation:
    lignes = dossier.marchandises
    conditions = {
        condition
        for condition, vraie in (
            (Condition.CONTROLE_TECHNIQUE, any(m.controle_technique for m in lignes)),
            (Condition.AUTORISATION, any(m.autorisation_importation for m in lignes)),
            (Condition.DANGEREUSE, any(m.dangereuse for m in lignes)),
            (Condition.CONTENEUR, bool(dossier.conteneurs)),
        )
        if vraie
    }
    modes: set[Mode] = {e.mode for e in dossier.expeditions} or {dossier.mode}
    return Situation(
        sens=dossier.sens,
        modes=modes,
        codes_ngp={m.code_ngp for m in lignes if m.code_ngp},
        conditions=conditions,
    )
