"""Changements à recopier sur un poste."""

from datetime import timedelta
from hashlib import sha256

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, selectinload
from transivar_shared.acces import AgenceLecture
from transivar_shared.dossiers import DossierLecture
from transivar_shared.regles import JeuLecture
from transivar_shared.synchronisation import Changements, PaquetDossier

from transivar_server.config import lire_configuration
from transivar_server.modules.acces.autorisation import Acteur
from transivar_server.modules.agences.modeles import Agence
from transivar_server.modules.declarations import etapes
from transivar_server.modules.declarations import service as declarations
from transivar_server.modules.documents import service as documents
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.echeances import service as echeances
from transivar_server.modules.echeances.calcul import OUVERTS
from transivar_server.modules.regles.service import jeu_applicable
from transivar_server.modules.risques import service as risques
from transivar_server.modules.synchronisation.changements import DOSSIER, TIERS
from transivar_server.modules.synchronisation.modeles import Changement
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.modules.tiers.service import lecture
from transivar_server.noyau.audit import noter
from transivar_server.noyau.modeles import maintenant

LOT = 500
# Un dossier complet demande plus de calcul qu'un tiers.
LOT_DOSSIERS = 25
# Un dossier clôturé reste sur les postes pendant cette durée.
JOURS_CLOTURES = 30


def _paquet(session: Session, dossier: Dossier) -> PaquetDossier:
    return PaquetDossier(
        dossier=DossierLecture.model_validate(dossier),
        documents=documents.etat(session, dossier),
        declarations=[
            declarations.lecture(session, dossier, d) for d in declarations.lister(session, dossier)
        ],
        etapes=etapes.lister(session, dossier),
        echeances=echeances.du_dossier(session, dossier),
        risque=risques.du_dossier(session, dossier),
    )


def changements(
    session: Session, acteur: Acteur, depuis: int, perimetre: str, lot_dossiers: int = LOT_DOSSIERS
) -> Changements:
    """Lot suivant, du plus ancien changement au plus récent."""
    agences = session.scalars(
        select(Agence)
        .where(Agence.supprime_le.is_(None), acteur.filtre_agences(Agence.id))
        .order_by(Agence.code)
    ).all()
    regles = jeu_applicable(session)
    jours = lire_configuration().hors_ligne_jours
    resume = [acteur.utilisateur.role, str(regles and regles.id)]
    resume += [f"{a.id}/{a.version}" for a in agences]
    actuel = sha256("|".join(resume).encode()).hexdigest()[:32]
    # Lu avant les données : ce qui est validé ensuite sera envoyé au prochain appel.
    dernier = session.scalar(select(func.max(Changement.numero))) or 0
    # Un repère trop grand vient d'une base restaurée depuis une sauvegarde.
    repartir = perimetre != actuel or depuis > dernier
    if not jours:
        return Changements(perimetre="", repartir=True, repere=0, reste=False, jours=0)
    if repartir:
        depuis = 0
        noter(session, "copie_locale", "dossier")

    limite = maintenant() - timedelta(days=JOURS_CLOTURES)
    lignes = session.execute(
        select(Changement.objet, Changement.objet_id, Changement.numero)
        .outerjoin(Dossier, and_(Changement.objet == DOSSIER, Dossier.id == Changement.objet_id))
        .where(
            Changement.numero > depuis,
            Changement.numero <= dernier,
            or_(
                Changement.objet == TIERS,
                and_(
                    acteur.filtre_agences(Changement.agence_id),
                    or_(Dossier.statut.in_(OUVERTS), Changement.date >= limite),
                ),
            ),
        )
        .order_by(Changement.numero)
        .limit(LOT + 1)
    ).all()
    retenues, nombre = [], 0
    for ligne in lignes[:LOT]:
        nombre += ligne.objet == DOSSIER
        if nombre > lot_dossiers:
            break
        retenues.append(ligne)
    reste = len(retenues) < len(lignes)
    resultat = Changements(
        perimetre=actuel,
        repartir=repartir,
        repere=retenues[-1].numero if reste else dernier,
        reste=reste,
        jours=jours,
    )
    if repartir:
        resultat.agences = [AgenceLecture.model_validate(a) for a in agences]
        resultat.regles = JeuLecture.model_validate(regles) if regles else None

    ids = {objet: [r.objet_id for r in retenues if r.objet == objet] for objet in (DOSSIER, TIERS)}
    for tiers in session.scalars(select(Tiers).where(Tiers.id.in_(ids[TIERS]))):
        if tiers.supprime_le:
            resultat.supprimes.append(tiers.id)
        else:
            # Les coordonnées bancaires ne sont jamais recopiées en entier sur un poste.
            resultat.tiers.append(lecture(tiers, banque=False))
    requete = (
        select(Dossier)
        .where(Dossier.id.in_(ids[DOSSIER]))
        .options(
            selectinload(Dossier.marchandises),
            selectinload(Dossier.expeditions),
            selectinload(Dossier.conteneurs),
            selectinload(Dossier.evenements),
            selectinload(Dossier.correspondant),
        )
    )
    for dossier in session.scalars(requete):
        if dossier.supprime_le:
            resultat.supprimes.append(dossier.id)
        else:
            resultat.dossiers.append(_paquet(session, dossier))
    return resultat
