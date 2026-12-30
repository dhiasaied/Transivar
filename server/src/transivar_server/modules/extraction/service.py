"""Demandes de lecture, vérification des valeurs proposées et réglages."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, joinedload
from transivar_shared.commun import details_validation, normaliser
from transivar_shared.dossiers import StatutDossier
from transivar_shared.erreurs import CodeErreur, DetailErreur
from transivar_shared.extraction import (
    CHAMPS,
    AnalyseLecture,
    AnalyseResume,
    ChampLu,
    ChoixGroupe,
    Cible,
    Decision,
    Existant,
    GroupeLu,
    ReglageLecture,
    ReglageSaisie,
    StatutAnalyse,
    ValidationAnalyse,
    controler,
    en_texte,
)

from transivar_server.config import lire_configuration
from transivar_server.modules.acces.autorisation import Acteur
from transivar_server.modules.documents import service as documents
from transivar_server.modules.documents.modeles import Document, VersionDocument
from transivar_server.modules.dossiers import service as dossiers
from transivar_server.modules.dossiers.modeles import Conteneur, Dossier, Expedition, Marchandise
from transivar_server.modules.extraction.lecteur import langues
from transivar_server.modules.extraction.modeles import (
    REGLAGE_ID,
    Analyse,
    ChampPropose,
    ReglageExtraction,
)
from transivar_server.modules.regles.service import contenu_applicable
from transivar_server.noyau.audit import noter
from transivar_server.noyau.depot import champ_refuse, introuvable, refus, verifier_version
from transivar_server.noyau.erreurs import ErreurMetier
from transivar_server.noyau.modeles import maintenant

MODELES: dict[Cible, Any] = {
    Cible.MARCHANDISE: Marchandise,
    Cible.EXPEDITION: Expedition,
    Cible.CONTENEUR: Conteneur,
}
# Champs qui permettent de reconnaître un élément déjà dans le dossier.
IDENTITE = {
    Cible.EXPEDITION: ("titre",),
    Cible.CONTENEUR: ("numero",),
    Cible.MARCHANDISE: ("designation", "code_ngp"),
}


# Réglages


def lire_reglage(session: Session) -> ReglageExtraction:
    """Réglages enregistrés, ou ceux d'origine : lecture automatique, sans IA."""
    return session.get(ReglageExtraction, REGLAGE_ID) or ReglageExtraction(
        id=REGLAGE_ID,
        version=0,
        modifie_le=maintenant(),
        **ReglageSaisie().model_dump(exclude={"cle", "effacer_cle"}),
    )


def debut_du_mois() -> datetime:
    return maintenant().astimezone().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def detailler_reglage(session: Session) -> ReglageLecture:
    reglage = lire_reglage(session)
    envoyes, entree, sortie = session.execute(
        select(
            func.count(),
            func.coalesce(func.sum(Analyse.jetons_entree), 0),
            func.coalesce(func.sum(Analyse.jetons_sortie), 0),
        ).where(Analyse.envoyee_le >= debut_du_mois())
    ).one()
    return ReglageLecture(
        **{c: getattr(reglage, c) for c in ReglageLecture.model_fields if hasattr(reglage, c)},
        envoyes=envoyes,
        jetons_entree=entree,
        jetons_sortie=sortie,
        langues_ocr=langues(str(lire_configuration().tessdata_dossier)),
    )


def regler(session: Session, version: int, donnees: ReglageSaisie) -> None:
    reglage = lire_reglage(session)
    verifier_version(reglage, version)
    cle = None if donnees.effacer_cle else reglage.cle
    if donnees.cle:
        cle = donnees.cle
    if donnees.ia_active and cle is None:
        raise champ_refuse("cle", "Indiquez la clé du service d'IA pour l'activer.")
    if donnees.ia_active and not donnees.transfert_autorise:
        raise champ_refuse(
            "transfert_autorise", "Confirmez que l'envoi des documents est autorisé."
        )
    if version == 0:
        reglage = ReglageExtraction(id=REGLAGE_ID)
        session.add(reglage)
    for champ, valeur in donnees.model_dump(exclude={"cle", "effacer_cle"}).items():
        setattr(reglage, champ, valeur)
    if cle != reglage.cle:
        reglage.cle = cle
    session.flush()


# Demandes de lecture


def _remplacer(session: Session, document_id: UUID) -> None:
    ancienne = session.scalar(
        select(Analyse)
        .where(Analyse.document_id == document_id, Analyse.statut != StatutAnalyse.REMPLACEE)
        .with_for_update()
    )
    if ancienne:
        ancienne.statut = StatutAnalyse.REMPLACEE
        # Avant l'ajout suivant : la base n'accepte qu'une lecture courante par document.
        session.flush()


def demander(session: Session, document: Document) -> Analyse:
    _remplacer(session, document.id)
    analyse = Analyse(document_id=document.id, version_id=document.versions[0].id)
    session.add(analyse)
    session.flush()
    return analyse


def _apres_depot(session: Session, document: Document, version: VersionDocument) -> None:
    if lire_reglage(session).automatique:
        demander(session, document)
    else:
        # Les valeurs lues dans l'ancienne version ne doivent plus être proposées.
        _remplacer(session, document.id)


documents.APRES_DEPOT.append(_apres_depot)


def relancer(session: Session, document: Document) -> Analyse:
    en_marche = session.scalar(
        select(Analyse.id).where(
            Analyse.document_id == document.id,
            Analyse.statut.in_([s for s in StatutAnalyse if s.en_marche]),
        )
    )
    if en_marche:
        raise refus("Ce document est déjà en cours de lecture.")
    return demander(session, document)


# Rapprochement avec le contenu du dossier


def existants(dossier: Dossier, document: Document) -> list[Existant]:
    """Éléments du dossier que les valeurs peuvent compléter, avec leurs valeurs actuelles."""
    elements: list[tuple[Cible, Any, str]] = [
        (Cible.DOCUMENT, document, document.libelle),
        (Cible.DOSSIER, dossier, dossier.numero),
        *((Cible.EXPEDITION, e, e.titre or e.mode.libelle) for e in dossier.expeditions),
        *((Cible.CONTENEUR, c, c.numero) for c in dossier.conteneurs),
        *((Cible.MARCHANDISE, m, m.designation) for m in dossier.marchandises),
    ]
    return [
        Existant(
            cible=cible,
            id=element.id,
            version=element.version,
            libelle=libelle,
            valeurs={champ: en_texte(getattr(element, champ)) for champ in CHAMPS[cible]},
        )
        for cible, element, libelle in elements
    ]


def rapprocher(presents: list[Existant], cible: Cible, valeurs: dict[str, str]) -> Existant | None:
    """Élément du dossier dont parle le document, s'il se reconnaît sans ambiguïté."""
    candidats = [e for e in presents if e.cible is cible]
    if not cible.multiple:
        return candidats[0]
    nommes = {c: normaliser(valeurs[c]) for c in IDENTITE[cible] if c in valeurs}
    if not nommes:
        # Un poids total, sans désignation, ne peut décrire que l'unique marchandise.
        return candidats[0] if len(candidats) == 1 else None
    exacts = [
        e for e in candidats if all(normaliser(e.valeurs[c] or "") == v for c, v in nommes.items())
    ]
    if len(exacts) == 1:
        return exacts[0]
    if cible is Cible.EXPEDITION and len(candidats) == 1 and not candidats[0].valeurs["titre"]:
        return candidats[0]
    return None


# Consultation


def ouvrir(session: Session, acteur: Acteur, id_: UUID) -> tuple[Analyse, Dossier]:
    analyse = session.get(Analyse, id_)
    if analyse is None or analyse.document.supprime_le:
        raise introuvable()
    return analyse, dossiers.ouvrir(session, acteur, analyse.document.dossier_id)


def resumer(analyse: Analyse, dossier: Dossier) -> AnalyseResume:
    return AnalyseResume(
        id=analyse.id,
        dossier_id=dossier.id,
        dossier_numero=dossier.numero,
        client=dossier.client.raison_sociale,
        document_id=analyse.document_id,
        document=analyse.document.libelle,
        statut=analyse.statut,
        moteur=analyse.moteur,
        message=analyse.message,
        restants=sum(c.decision is Decision.ATTENTE for c in analyse.champs),
        demandee_le=analyse.demandee_le,
    )


def groupes(analyse: Analyse) -> dict[tuple[Cible, int], list[ChampPropose]]:
    resultat: dict[tuple[Cible, int], list[ChampPropose]] = {}
    ordre = list(Cible)
    for champ in sorted(analyse.champs, key=lambda c: (ordre.index(c.cible), c.rang, c.ordre)):
        resultat.setdefault((champ.cible, champ.rang), []).append(champ)
    return resultat


def detailler(session: Session, analyse: Analyse, dossier: Dossier) -> AnalyseLecture:
    presents = existants(dossier, analyse.document)
    lus = []
    for (cible, rang), champs in groupes(analyse).items():
        connu = rapprocher(presents, cible, {c.champ: c.valeur for c in champs})
        lus.append(
            GroupeLu(
                cible=cible,
                rang=rang,
                cible_id=connu.id if connu else None,
                champs=[ChampLu.model_validate(c) for c in champs],
            )
        )
    mime = analyse.fichier.mime
    return AnalyseLecture(
        **dict(resumer(analyse, dossier)),
        pages=analyse.pages,
        affichable=mime == "application/pdf" or mime.startswith("image/"),
        modifiable=dossier.statut.modifiable and analyse.statut is StatutAnalyse.A_VERIFIER,
        types={e.code: e.libelle for e in contenu_applicable(session).exigences},
        groupes=lus,
        existants=presents,
    )


def a_verifier(acteur: Acteur) -> Select[Analyse]:
    return (
        select(Analyse)
        .join(Analyse.document)
        .join(Dossier, Dossier.id == Document.dossier_id)
        .where(
            Analyse.statut == StatutAnalyse.A_VERIFIER,
            Document.supprime_le.is_(None),
            Dossier.supprime_le.is_(None),
            Dossier.statut.in_([s for s in StatutDossier if s.modifiable]),
            acteur.filtre_agences(Dossier.agence_id),
        )
        .options(joinedload(Analyse.document))
        .order_by(Analyse.demandee_le, Analyse.id)
    )


def du_dossier(session: Session, dossier: Dossier) -> list[AnalyseResume]:
    requete = (
        select(Analyse)
        .join(Analyse.document)
        .where(
            Document.dossier_id == dossier.id,
            Document.supprime_le.is_(None),
            Analyse.statut != StatutAnalyse.REMPLACEE,
        )
    )
    return [resumer(a, dossier) for a in session.scalars(requete)]


# Validation


def _refuser(cible: Cible, rang: int, erreur: ValidationError) -> ErreurMetier:
    """Rattache chaque erreur à la case de l'écran qui l'a causée."""
    details = [
        DetailErreur(champ=f"{cible}.{rang}.{d.champ}", message=d.message)
        for d in details_validation(erreur.errors())
    ]
    return ErreurMetier("Certaines valeurs sont à corriger.", CodeErreur.VALIDATION, 422, details)


def _actuelles(cible: Cible, element: Any) -> dict[str, Any]:
    return {c: getattr(element, c) for c in cible.saisie.model_fields}


def _enregistrer(
    session: Session,
    acteur: Acteur,
    dossier: Dossier,
    document: Document,
    choix: ChoixGroupe,
    retenues: dict[str, str],
) -> dict[str, str | None]:
    """Applique les valeurs par les mêmes règles qu'une saisie, puis rend leur écriture."""
    cible = choix.cible
    element: Any
    if choix.cible_id is None or choix.version is None:
        if not cible.multiple:
            raise champ_refuse(f"{cible}.{choix.rang}", "Indiquez l'élément à compléter.")
        element = MODELES[cible]()
        depart: dict[str, Any] = {"mode": dossier.mode} if cible is Cible.EXPEDITION else {}
    else:
        if cible is Cible.DOSSIER:
            element = dossier
        elif cible is Cible.DOCUMENT:
            element = document
        else:
            element = dossiers.charger_element(
                session, dossier, MODELES[cible], choix.cible_id, choix.version
            )
        if element.id != choix.cible_id:
            raise introuvable()
        verifier_version(element, choix.version)
        depart = _actuelles(cible, element)
    if cible is Cible.DOCUMENT and retenues.get("type", depart["type"]) != depart["type"]:
        # Le nouveau type apporte son propre libellé.
        depart["libelle"] = None
    donnees: Any
    try:
        donnees = cible.saisie.model_validate(depart | retenues)
    except ValidationError as erreur:
        raise _refuser(cible, choix.rang, erreur) from None
    if cible is Cible.DOSSIER:
        dossiers.modifier(session, acteur, dossier.id, element.version, donnees)
    elif cible is Cible.DOCUMENT:
        documents.renseigner(session, document, donnees)
    else:
        dossiers.enregistrer_element(session, dossier, element, donnees)
    session.flush()
    return {champ: en_texte(getattr(donnees, champ)) for champ in retenues}


def valider(session: Session, acteur: Acteur, id_: UUID, demande: ValidationAnalyse) -> Analyse:
    """Seul passage entre une valeur lue et le dossier : la décision d'un utilisateur."""
    trouvee, dossier = ouvrir(session, acteur, id_)
    dossier = dossiers.ouvrir_pour_modifier(session, acteur, dossier.id)
    analyse = session.scalars(
        select(Analyse)
        .where(Analyse.id == trouvee.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if analyse.statut is not StatutAnalyse.A_VERIFIER:
        raise refus("Ces valeurs ne sont plus à vérifier. Rechargez le document.")
    attendus = groupes(analyse)
    touches: set[UUID] = set()
    bilan = {Decision.ACCEPTEE: 0, Decision.CORRIGEE: 0, Decision.REFUSEE: 0}
    # L'ordre des cibles : le document et le dossier avant ce qu'ils contiennent.
    ordre = list(Cible)
    for choix in sorted(demande.groupes, key=lambda g: (ordre.index(g.cible), g.rang)):
        if not acteur.peut(choix.cible.permission):
            raise ErreurMetier(
                f"Votre rôle ne permet pas de modifier : {choix.cible.libelle.lower()}.",
                CodeErreur.ACCES_REFUSE,
                403,
            )
        champs = attendus.pop((choix.cible, choix.rang), [])
        en_attente = {c.champ: c for c in champs if c.decision is Decision.ATTENTE}
        if not en_attente or en_attente.keys() != choix.valeurs.keys():
            raise refus("Chaque valeur proposée doit être retenue ou écartée. Rechargez l'écran.")
        if choix.cible_id and choix.cible_id in touches:
            raise champ_refuse(
                f"{choix.cible}.{choix.rang}", "Cet élément est déjà choisi pour d'autres valeurs."
            )
        if choix.cible_id:
            touches.add(choix.cible_id)
        retenues = {c: v for c, v in choix.valeurs.items() if v}
        ecrites = (
            _enregistrer(session, acteur, dossier, analyse.document, choix, retenues)
            if retenues
            else {}
        )
        for nom, champ in en_attente.items():
            finale = ecrites.get(nom)
            if finale is None:
                decision = Decision.REFUSEE
            elif finale == controler(champ.cible, nom, champ.valeur)[0]:
                decision = Decision.ACCEPTEE
            else:
                decision = Decision.CORRIGEE
            champ.valeur_retenue, champ.decision = finale, decision
            champ.valide_par, champ.valide_le = acteur.utilisateur.id, maintenant()
            bilan[decision] += 1
    if all(c.decision is not Decision.ATTENTE for c in analyse.champs):
        analyse.statut = StatutAnalyse.TERMINEE
    gardees = bilan[Decision.ACCEPTEE] + bilan[Decision.CORRIGEE]
    dossiers.ajouter_evenement(
        session,
        dossier,
        f"Valeurs lues vérifiées : {analyse.document.libelle}\n"
        f"Retenues : {gardees}, dont corrigées : {bilan[Decision.CORRIGEE]}. "
        f"Écartées : {bilan[Decision.REFUSEE]}.",
    )
    noter(
        session,
        "validation_lecture",
        "analyse_document",
        analyse.id,
        apres={str(d): n for d, n in bilan.items()},
    )
    session.flush()
    # Relu en entier : le dossier vient de changer.
    session.expire_all()
    return analyse
