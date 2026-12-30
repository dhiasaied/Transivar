"""Lit en arrière-plan les documents déposés, sans jamais toucher au dossier."""

import logging
from datetime import timedelta
from threading import Event, Thread
from uuid import UUID

from sqlalchemy import Connection, Engine, event, func, or_, select, text
from sqlalchemy.orm import Session, SessionTransaction
from transivar_shared.commun import normaliser
from transivar_shared.extraction import CHAMPS, Cible, Decision, StatutAnalyse

from transivar_server.modules.documents import stockage
from transivar_server.modules.documents.modeles import Document
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.extraction import ia, regles_locales
from transivar_server.modules.extraction.confiance import ValeurNotee, noter_valeurs
from transivar_server.modules.extraction.lecture import LectureImpossible, TexteLu, lire_fichier
from transivar_server.modules.extraction.modeles import Analyse, ChampPropose
from transivar_server.modules.extraction.proposition import REGLES_LOCALES, Extraction
from transivar_server.modules.extraction.service import (
    debut_du_mois,
    existants,
    lire_reglage,
    rapprocher,
)
from transivar_server.modules.regles.service import contenu_applicable
from transivar_server.noyau.audit import Auteur, noter
from transivar_server.noyau.erreurs import ErreurMetier
from transivar_server.noyau.modeles import maintenant

journal = logging.getLogger("transivar.extraction")
AUTEUR = Auteur("Lecture automatique")
TENTATIVES = 3
# Au-delà, le serveur qui lisait ce document s'est sans doute arrêté.
ABANDON = timedelta(minutes=20)
VERROU_PLAFOND = 7_246_004


class Atelier:
    def __init__(self, moteur: Engine, intervalle: int) -> None:
        self._moteur, self._intervalle = moteur, intervalle
        self._arret = Event()
        self._fil = Thread(target=self._surveiller, name="extraction", daemon=True)

    def demarrer(self) -> None:
        if self._intervalle:
            self._fil.start()

    def arreter(self) -> None:
        self._arret.set()
        if self._fil.is_alive():
            # Une lecture interrompue est reprise plus tard par un autre serveur.
            self._fil.join(timeout=10)

    def _surveiller(self) -> None:
        while not self._arret.wait(self._intervalle):
            try:
                while not self._arret.is_set() and self.passer():
                    pass
            except Exception:
                journal.exception("lecture des documents interrompue")

    def passer(self) -> bool:
        """Lit un document en attente ; faux s'il n'y en a pas."""
        id_ = self._prendre()
        if id_ is None:
            return False
        try:
            _Lecture(self._moteur, id_).faire()
        except (LectureImpossible, ErreurMetier) as erreur:
            self._terminer(id_, StatutAnalyse.ECHEC, str(erreur))
        except Exception:
            # Reprise au prochain passage, jusqu'au nombre de tentatives prévu.
            self._terminer(id_, StatutAnalyse.ATTENTE, None)
            raise
        return True

    def _prendre(self) -> UUID | None:
        with ouvrir_session(self._moteur) as session:
            analyse = session.scalar(
                select(Analyse)
                .where(
                    or_(
                        Analyse.statut == StatutAnalyse.ATTENTE,
                        (Analyse.statut == StatutAnalyse.EN_COURS)
                        & (Analyse.prise_le < maintenant() - ABANDON),
                    )
                )
                .order_by(Analyse.demandee_le)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if analyse is None:
                return None
            if analyse.tentatives >= TENTATIVES:
                analyse.statut = StatutAnalyse.ECHEC
                analyse.message = "La lecture a échoué plusieurs fois."
                session.commit()
                return self._prendre()
            analyse.statut = StatutAnalyse.EN_COURS
            analyse.prise_le = maintenant()
            analyse.tentatives += 1
            session.commit()
            return analyse.id

    def _terminer(self, id_: UUID, statut: StatutAnalyse, message: str | None) -> None:
        with ouvrir_session(self._moteur) as session:
            analyse = session.get_one(Analyse, id_, with_for_update=True)
            if analyse.statut is StatutAnalyse.EN_COURS:
                analyse.statut, analyse.message = statut, message
            session.commit()


def ouvrir_session(moteur: Engine) -> Session:
    """Session de la lecture : la base y refuse toute écriture dans le dossier."""
    session = Session(moteur, expire_on_commit=False)
    session.info["auteur"] = AUTEUR
    event.listen(session, "after_begin", _proteger)
    return session


def _proteger(_: Session, __: SessionTransaction, connexion: Connection) -> None:
    connexion.execute(text("SELECT set_config('transivar.extraction', '1', true)"))


class _Lecture:
    def __init__(self, moteur: Engine, id_: UUID) -> None:
        self._moteur, self._id = moteur, id_

    def faire(self) -> None:
        with ouvrir_session(self._moteur) as session:
            analyse = session.get_one(Analyse, self._id)
            fichier, document = analyse.fichier, analyse.document
            types = {e.code: e.libelle for e in contenu_applicable(session).exigences}
            reglage = lire_reglage(session)
            cle = reglage.cle if reglage.ia_active and reglage.transfert_autorise else None
            acces = ia.Acces(cle, reglage.modele) if cle else None
        # Hors transaction : la lecture peut durer plusieurs minutes.
        octets = stockage.relire(fichier.id)
        texte = lire_fichier(octets, fichier.mime, images=acces is not None)
        locale = regles_locales.extraire(
            "\n".join(p.texte for p in texte.pages), types, document.type
        )
        lue, message = locale, None
        illisible = texte.vide and not any(p.image for p in texte.pages)
        if acces and not illisible:
            if self._autoriser_envoi(reglage.plafond, acces, document):
                lue, message = self._interroger(texte, acces, types, locale)
            else:
                message = "Plafond mensuel de l'IA atteint : lecture par les règles locales."
        if texte.vide and not lue.valeurs:
            message = "Aucun texte n'a été reconnu dans ce fichier."
        elif texte.total > len(texte.pages):
            suite = f"Seules les {len(texte.pages)} premières pages ont été lues."
            message = f"{message}\n{suite}" if message else suite
        self._proposer(texte, lue, locale if lue is not locale else None, types, message)

    def _autoriser_envoi(self, plafond: int, acces: ia.Acces, document: Document) -> bool:
        """Compte et journalise l'envoi avant qu'il ait lieu."""
        with ouvrir_session(self._moteur) as session:
            session.execute(text("SELECT pg_advisory_xact_lock(:v)"), {"v": VERROU_PLAFOND})
            envoyes = session.scalar(
                select(func.count()).where(Analyse.envoyee_le >= debut_du_mois())
            )
            if (envoyes or 0) >= plafond:
                return False
            session.get_one(Analyse, self._id).envoyee_le = maintenant()
            noter(session, "envoi_ia", "document", document.id, apres={"modele": acces.modele})
            session.commit()
        return True

    def _interroger(
        self, texte: TexteLu, acces: ia.Acces, types: dict[str, str], locale: Extraction
    ) -> tuple[Extraction, str | None]:
        try:
            return ia.extraire(texte, acces, types), None
        except ia.IAIndisponible as erreur:
            entree, sortie = erreur.jetons
            repli = Extraction(locale.valeurs, REGLES_LOCALES, entree, sortie)
            return repli, f"Lecture par les règles locales : {erreur}."

    def _proposer(
        self,
        texte: TexteLu,
        lue: Extraction,
        locale: Extraction | None,
        types: dict[str, str],
        message: str | None,
    ) -> None:
        with ouvrir_session(self._moteur) as session:
            analyse = session.get_one(Analyse, self._id, with_for_update=True)
            if analyse.statut is not StatutAnalyse.EN_COURS:
                # Une version plus récente du fichier a pris la suite.
                return
            document = analyse.document
            dossier = session.get_one(Dossier, document.dossier_id)
            permis = [
                v for v in lue.valeurs if (v.cible, v.champ) != (Cible.DOCUMENT, "type")
                or v.valeur in types
            ]  # fmt: skip
            notees = noter_valeurs(
                permis,
                texte,
                locale.valeurs if locale else None,
                _ailleurs(session, dossier, document),
            )
            for notee in _utiles(notees, dossier, document):
                session.add(
                    ChampPropose(
                        analyse_id=analyse.id,
                        cible=notee.lue.cible,
                        rang=notee.lue.rang,
                        champ=notee.lue.champ,
                        ordre=CHAMPS[notee.lue.cible].index(notee.lue.champ),
                        valeur=notee.valeur,
                        score=notee.score,
                        controles=notee.controles,
                        extrait=notee.extrait,
                        page=notee.page,
                    )
                )
            session.flush()
            session.refresh(analyse)
            analyse.statut = (
                StatutAnalyse.A_VERIFIER if analyse.champs else StatutAnalyse.SANS_RESULTAT
            )
            analyse.moteur, analyse.message = lue.moteur, message
            analyse.pages = len(texte.pages)
            analyse.jetons_entree += lue.jetons_entree
            analyse.jetons_sortie += lue.jetons_sortie
            session.commit()


def _ailleurs(
    session: Session, dossier: Dossier, document: Document
) -> dict[tuple[Cible, str], set[str]]:
    """Valeurs déjà saisies dans le dossier ou lues dans ses autres documents."""
    connues: dict[tuple[Cible, str], set[str]] = {}
    for present in existants(dossier, document):
        if present.cible is Cible.DOCUMENT:
            continue
        for champ, valeur in present.valeurs.items():
            # La devise d'un dossier est remplie d'office : elle ne confirme rien.
            if valeur and champ != "devise":
                connues.setdefault((present.cible, champ), set()).add(normaliser(valeur))
    autres = session.execute(
        select(ChampPropose.cible, ChampPropose.champ, ChampPropose.valeur)
        .join(Analyse, Analyse.id == ChampPropose.analyse_id)
        .join(Document, Document.id == Analyse.document_id)
        .where(
            Document.dossier_id == dossier.id,
            Document.id != document.id,
            Document.supprime_le.is_(None),
            Analyse.statut != StatutAnalyse.REMPLACEE,
            ChampPropose.cible != Cible.DOCUMENT,
            ChampPropose.decision != Decision.REFUSEE,
        )
    )
    for cible, champ, valeur in autres:
        connues.setdefault((cible, champ), set()).add(normaliser(valeur))
    return connues


def _utiles(notees: list[ValeurNotee], dossier: Dossier, document: Document) -> list[ValeurNotee]:
    """Écarte ce que le dossier contient déjà : il n'y a rien à y décider."""
    presents = existants(dossier, document)
    par_groupe: dict[tuple[Cible, int], list[ValeurNotee]] = {}
    for notee in notees:
        par_groupe.setdefault((notee.lue.cible, notee.lue.rang), []).append(notee)
    gardees = []
    for (cible, _), groupe in par_groupe.items():
        connu = rapprocher(presents, cible, {n.lue.champ: n.valeur for n in groupe})
        if connu:
            groupe = [
                n
                for n in groupe
                if normaliser(connu.valeurs[n.lue.champ] or "") != normaliser(n.valeur)
            ]
        gardees += groupe
    return gardees
