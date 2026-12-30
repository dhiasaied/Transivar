"""Client du serveur qui se replie sur la copie locale quand la connexion manque."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import sqlcipher3
from pydantic import BaseModel, TypeAdapter
from pydantic_core import to_jsonable_python
from transivar_shared.acces import DemandeConnexion, Profil
from transivar_shared.commun import Page, Saisie
from transivar_shared.documents import FORMATS, TAILLE_DOCUMENT, DocumentSaisie
from transivar_shared.dossiers import DossierLecture, DossierResume, Note, StatutDossier
from transivar_shared.erreurs import CodeErreur
from transivar_shared.synchronisation import (
    Action,
    Changements,
    Objet,
    Operation,
    ResultatOperation,
)
from transivar_shared.tiers import TiersLecture

from transivar_desktop.noyau import copie as copie_locale
from transivar_desktop.noyau.client_api import (
    ClientApi,
    ErreurApi,
    ServeurInjoignable,
    SessionExpiree,
)
from transivar_desktop.noyau.copie import LISTES, MASQUE, PARTIES, Bilan, CopieLocale
from transivar_desktop.noyau.protection import ProtectionIndisponible

SANS_CONNEXION = "Cette action demande une connexion au serveur."
NON_COPIE = "Ces informations ne s'actualisent qu'avec une connexion au serveur."
OBJETS = {partie: objet for objet, partie in LISTES.items()} | {
    "documents": Objet.DOCUMENT,
    "notes": Objet.NOTE,
}


@dataclass(frozen=True)
class Demande:
    """Écriture possible sans connexion."""

    objet: Objet
    action: Action
    id: UUID
    dossier_id: UUID | None = None


def analyser(methode: str, chemin: str) -> Demande | None:
    """Reconnaît les écritures possibles sans connexion ; toute autre demande le serveur."""
    morceaux = chemin.strip("/").split("/")
    try:
        match methode, morceaux:
            case "POST", ["dossiers"]:
                return Demande(Objet.DOSSIER, Action.CREER, uuid4())
            case "PUT", ["dossiers", id_]:
                return Demande(Objet.DOSSIER, Action.MODIFIER, UUID(id_))
            case "POST", ["tiers"]:
                return Demande(Objet.TIERS, Action.CREER, uuid4())
            case "PUT", ["tiers", id_]:
                return Demande(Objet.TIERS, Action.MODIFIER, UUID(id_))
            case "POST", ["dossiers", dossier, partie] if partie in OBJETS:
                return Demande(OBJETS[partie], Action.CREER, uuid4(), UUID(dossier))
            case "PUT", ["dossiers", dossier, partie, id_] if (
                partie in OBJETS and OBJETS[partie].modifiable
            ):
                return Demande(OBJETS[partie], Action.MODIFIER, UUID(id_), UUID(dossier))
    except ValueError:
        pass
    return None


def _valeur(lecture: Any, champ: str) -> Any:
    """Valeur saisissable d'un élément affiché : l'identifiant plutôt que la fiche citée."""
    if champ in copie_locale.TIERS_CITES:
        cite = getattr(lecture, copie_locale.TIERS_CITES[champ])
        return cite.id if cite else None
    return getattr(lecture, champ)


def _egales(a: Any, b: Any) -> bool:
    return set(a) == set(b) if isinstance(a, list) else bool(a == b)


def _nommer(objet: Objet, donnees: Any) -> str:
    champ = {
        Objet.TIERS: "raison_sociale",
        Objet.MARCHANDISE: "designation",
        Objet.CONTENEUR: "numero",
        Objet.EXPEDITION: "titre",
        Objet.DOSSIER: "reference_client",
    }.get(objet)
    return (getattr(donnees, champ) if champ else None) or ""


class ClientPoste(ClientApi):
    def __init__(
        self, adresse: str, racine: Path, transport: httpx.BaseTransport | None = None
    ) -> None:
        super().__init__(adresse, transport)
        self._dossier = copie_locale.dossier_du_serveur(racine, adresse)
        self.copie: CopieLocale | None = None
        # Vrai tant que les écrans lisent la copie locale.
        self.local = False
        # Le serveur répond, mais il faut de nouveau saisir le mot de passe.
        self.a_reconnecter = False
        # Appelé depuis n'importe quel fil quand l'un de ces états change.
        self.au_changement: Callable[[], None] = lambda: None
        self._synchro = Lock()

    # Connexion

    def connecter(self, demande: DemandeConnexion) -> Profil:
        self._fermer_copie()
        try:
            profil = super().connecter(demande)
        except ServeurInjoignable as erreur:
            return self._connecter_sans_serveur(demande, erreur)
        try:
            self.copie = CopieLocale.ouvrir(self._dossier, profil.id)
        except (ProtectionIndisponible, sqlcipher3.Error, OSError):
            # Le travail en ligne reste possible ; seul le repli manque.
            copie_locale.journal.exception("copie locale indisponible")
            return profil
        self.copie.retenir_compte(profil, demande.mot_de_passe)
        # Ce qui a été saisi sans connexion part avant toute lecture du serveur.
        self.local = self.copie.utilisable and any(
            s.etat == "attente" for s in self.copie.saisies()
        )
        return profil

    def _connecter_sans_serveur(
        self, demande: DemandeConnexion, erreur: ServeurInjoignable
    ) -> Profil:
        copie = CopieLocale.chercher(self._dossier, demande.email)
        if copie is None:
            raise ServeurInjoignable(
                f"{erreur.message} Ce compte n'a pas encore travaillé sur ce poste : "
                "la première connexion demande le serveur."
            ) from erreur
        refus = ""
        if not copie.utilisable:
            refus = f"{erreur.message} La copie de ce poste est absente ou trop ancienne."
        elif not copie.verifier(demande.mot_de_passe):
            refus = (
                "Trop d'essais. Attendez que le serveur réponde pour vous connecter."
                if copie.bloquee
                else "Adresse ou mot de passe incorrect."
            )
        profil = copie.profil
        if refus or profil is None:
            copie.fermer()
            raise ErreurApi(refus)
        self.copie, self.local = copie, True
        return profil

    def deconnecter(self) -> None:
        super().deconnecter()
        self._fermer_copie()

    def _fermer_copie(self) -> None:
        # Attend la fin d'une synchronisation en cours.
        with self._synchro:
            if self.copie:
                self.copie.fermer()
            self.copie, self.local, self.a_reconnecter = None, False, False

    def passer_en_local(self) -> bool:
        """Bascule sur la copie si elle permet de travailler."""
        if self.copie is None or not self.copie.utilisable:
            return False
        if not self.local:
            self.local = True
            self.au_changement()
        return True

    # Appels des écrans

    def envoyer[T](
        self,
        methode: str,
        chemin: str,
        modele: type[T],
        corps: BaseModel | None = None,
        fichiers: dict[str, tuple[str, bytes]] | None = None,
        formulaire: dict[str, str] | None = None,
        **parametres: Any,
    ) -> T:
        # Vrai si l'écran n'avait que la copie locale, où le RIB est masqué.
        depuis_copie = parametres.pop("depuis_copie", False)

        def en_ligne() -> T:
            return super(ClientPoste, self).envoyer(
                methode, chemin, modele, corps, fichiers, formulaire, **parametres
            )

        copie = self.copie
        if methode == "GET":
            if not self.local:
                try:
                    resultat = en_ligne()
                except ServeurInjoignable:
                    if not self.passer_en_local():
                        raise
                else:
                    if copie:
                        copie.retenir(chemin, resultat)
                    return resultat
            return cast("T", self._lire_copie(chemin, modele, parametres))

        demande = analyser(methode, chemin)
        if copie is None or demande is None or not copie.utilisable:
            if self.local:
                raise ServeurInjoignable(SANS_CONNEXION)
            resultat = self._ecrire(en_ligne)
            if chemin == "/compte/mot-de-passe" and copie and isinstance(resultat, Profil):
                copie.retenir_compte(resultat, cast("Any", corps).nouveau)
            return resultat
        if demande.action is Action.CREER:
            donnees = corps
            if demande.objet is Objet.DOCUMENT:
                donnees = DocumentSaisie.model_validate_json((formulaire or {})["donnees"])
            fichier = (fichiers or {}).get("fichier")
            return cast("T", self._creer(copie, demande, cast("Saisie", donnees), fichier))
        if not self.local and not depuis_copie:
            try:
                return en_ligne()
            except ServeurInjoignable:
                # Sans risque même si le serveur a reçu la demande : renvoyer la même
                # modification ne change plus rien.
                if not self.passer_en_local():
                    raise
        return cast("T", self._modifier(copie, demande, cast("Saisie", corps), parametres))

    def _ecrire[T](self, appel: Callable[[], T]) -> T:
        try:
            return appel()
        except ServeurInjoignable as erreur:
            self.passer_en_local()
            raise ServeurInjoignable(
                f"{erreur.message} Cette action a peut-être été enregistrée : "
                "vérifiez au retour de la connexion avant de la refaire."
            ) from erreur

    def telecharger(self, chemin: str, **parametres: Any) -> bytes:
        morceaux = chemin.strip("/").split("/")
        if self.copie and len(morceaux) == 6 and morceaux[2] == "documents":
            # Document déposé sans connexion, pas encore envoyé.
            octets = self.copie.fichier_du_document(morceaux[3])
            if octets is not None:
                return octets
        if self.local:
            raise ServeurInjoignable(SANS_CONNEXION)
        return super().telecharger(chemin, **parametres)

    # Lecture de la copie

    def _lire_copie(self, chemin: str, modele: Any, parametres: dict[str, Any]) -> Any:
        copie = self.copie
        if copie is None:
            raise ServeurInjoignable(NON_COPIE)
        match chemin.strip("/").split("/"):
            case ["agences"]:
                return copie.agences
            case ["regles", "applicables"]:
                return copie.regles
            case ["dossiers"]:
                egalites = {f"$.dossier.{c}": parametres.get(c) for c in ("sens", "mode", "statut")}
                return self._page("dossier", egalites, parametres)
            case ["tiers"]:
                genre = parametres.get("genre")
                return self._page("tiers", {f"$.est_{genre}": 1 if genre else None}, parametres)
            case ["dossiers", id_]:
                return DossierLecture.model_validate(self._element("dossier", id_)["dossier"])
            case ["tiers", id_]:
                return TiersLecture.model_validate(self._element("tiers", id_))
            case ["dossiers", id_, partie] if partie in PARTIES:
                contenu = self._element("dossier", id_).get(partie)
                if contenu is None:
                    raise ServeurInjoignable("Cette partie du dossier n'a pas été copiée.")
                return TypeAdapter(modele).validate_python(contenu)
        raise ServeurInjoignable(NON_COPIE)

    def _page(self, genre: str, egalites: dict[str, Any], parametres: dict[str, Any]) -> Page[Any]:
        assert self.copie is not None  # noqa: S101
        page, taille = parametres.get("page", 1), parametres.get("taille", 50)
        elements, total = self.copie.chercher_elements(
            genre,
            parametres.get("q") or "",
            {c: v for c, v in egalites.items() if v is not None},
            page,
            taille,
        )
        lus: list[Any] = [
            DossierResume.model_validate(e["dossier"])
            if genre == "dossier"
            else TiersLecture.model_validate(e)
            for e in elements
        ]
        return Page(elements=lus, total=total, page=page, taille=taille)

    def _element(self, genre: str, id_: str) -> dict[str, Any]:
        assert self.copie is not None  # noqa: S101
        element = self.copie.element(genre, id_)
        if element is None:
            raise ServeurInjoignable("Cet élément n'est pas dans la copie de ce poste.")
        return element

    # Saisies

    def _creer(
        self,
        copie: CopieLocale,
        demande: Demande,
        donnees: Saisie,
        fichier: tuple[str, bytes] | None,
    ) -> Any:
        valeurs = donnees.model_dump(
            mode="json", exclude={"id"} if not demande.dossier_id else set()
        )
        if fichier:
            _controler_fichier(*fichier)
        libelle = f"{demande.objet.libelle} {_nommer(demande.objet, donnees)}".strip()
        if isinstance(donnees, Note):
            libelle = "Note"
        elif demande.objet is Objet.DOSSIER:
            libelle = f"Dossier {copie_locale.reference_provisoire(demande.id)}"
        if demande.dossier_id:
            dossier = self._dossier_ouvert(copie, demande.dossier_id)
            if dossier:
                libelle += f", dossier {dossier.numero}"
            if fichier:
                libelle += f" ({fichier[0]})"
        operation = Operation(
            cle=uuid4(),
            objet=demande.objet,
            action=Action.CREER,
            id=demande.id,
            dossier_id=demande.dossier_id,
            valeurs=valeurs,
            fait_le=datetime.now(UTC),
            hors_ligne=self.local,
        )
        # Gardée avant l'envoi : une coupure ne la perd pas et ne la double pas.
        copie.ajouter(operation, libelle, fichier)
        if self.local:
            self.au_changement()
        else:
            try:
                resultat = self._transmettre_operation(copie, operation)
            except ServeurInjoignable:
                self.passer_en_local()
            except ErreurApi:
                copie.abandonner(operation)
                raise
            else:
                copie.enregistrer_resultat(operation, resultat)
        if demande.objet is Objet.DOSSIER:
            return self.lire(f"/dossiers/{demande.id}", DossierLecture)
        if demande.objet is Objet.TIERS:
            return self.lire(f"/tiers/{demande.id}", TiersLecture)
        # Les écrans relisent le dossier entier après l'ajout d'un élément.
        return None

    def _dossier_ouvert(self, copie: CopieLocale, id_: UUID) -> DossierLecture | None:
        contenu = copie.element("dossier", id_)
        if contenu is None:
            if self.local:
                raise ServeurInjoignable("Ce dossier n'est pas dans la copie de ce poste.")
            return None
        dossier = DossierLecture.model_validate(contenu["dossier"])
        if self.local and not StatutDossier(dossier.statut).modifiable:
            raise ErreurApi("Ce dossier est clôturé ou annulé : il ne peut plus être modifié.")
        return dossier

    def _modifier(
        self,
        copie: CopieLocale,
        demande: Demande,
        donnees: Saisie,
        parametres: dict[str, Any],
    ) -> Any:
        objet = demande.objet
        lecture: Any
        suffixe = ""
        if objet is Objet.TIERS:
            lecture = TiersLecture.model_validate(self._element("tiers", str(demande.id)))
        else:
            dossier = self._dossier_ouvert(copie, demande.dossier_id or demande.id)
            assert dossier is not None  # noqa: S101
            lecture = dossier
            suffixe = f"dossier {dossier.numero}"
            if objet in LISTES:
                elements = getattr(dossier, LISTES[objet])
                lecture = next((e for e in elements if e.id == demande.id), None)
        if lecture is None or lecture.version != parametres.get("version"):
            # La saisie partait d'un autre état que celui de la copie.
            raise ErreurApi(
                "Cet élément a changé depuis son ouverture. Fermez cette fenêtre et rouvrez-le.",
                code=CodeErreur.CONFLIT_VERSION,
            )
        valeurs, base = {}, {}
        for champ in objet.saisie.model_fields:
            nouvelle, ancienne = getattr(donnees, champ), _valeur(lecture, champ)
            if champ == "rib" and (ancienne or "").startswith(MASQUE):
                if nouvelle and nouvelle[-4:] != ancienne[-4:]:
                    raise ErreurApi("Le RIB d'une fiche existante se modifie avec une connexion.")
                continue
            if not _egales(ancienne, nouvelle):
                valeurs[champ] = to_jsonable_python(nouvelle)
                base[champ] = to_jsonable_python(ancienne)
        if valeurs:
            nom = _nommer(objet, donnees) if objet is not Objet.DOSSIER else ""
            debut = "" if objet is Objet.DOSSIER else f"{objet.libelle} {nom}".strip()
            operation = Operation(
                cle=uuid4(),
                objet=objet,
                action=Action.MODIFIER,
                id=demande.id,
                dossier_id=demande.dossier_id,
                version=lecture.version,
                valeurs=valeurs,
                base=base,
                fait_le=datetime.now(UTC),
                hors_ligne=True,
            )
            libelle = ", ".join(m for m in (debut, suffixe) if m)
            copie.modifier(operation, libelle[:1].upper() + libelle[1:])
            self.au_changement()
        if objet is Objet.DOSSIER:
            return self._lire_copie(f"/dossiers/{demande.id}", DossierLecture, {})
        return None

    # Synchronisation

    def _transmettre_operation(self, copie: CopieLocale, operation: Operation) -> ResultatOperation:
        fichier = copie.fichier_de(operation.cle)
        return super().envoyer(
            "POST",
            "/synchronisation/operations",
            ResultatOperation,
            fichiers={"fichier": fichier} if fichier else None,
            formulaire={"operation": operation.model_dump_json()},
        )

    def synchroniser(self) -> Bilan | None:
        """Envoie les saisies puis reçoit les nouveautés. ``None`` si rien n'a pu être fait."""
        if not self._synchro.acquire(blocking=False):
            return None
        try:
            copie = self.copie
            if copie is None:
                return None
            bilan = Bilan()
            try:
                self._monter(copie, bilan)
                self._descendre(copie)
            except SessionExpiree:
                if not self.local:
                    raise
                self.a_reconnecter = True
                self.au_changement()
                return None
            except ServeurInjoignable:
                self.passer_en_local()
                return None
            with copie.verrou:
                # Une saisie ajoutée pendant l'échange garde le poste en local jusqu'au prochain.
                self.local = any(s.etat == "attente" and not s.bloquee for s in copie.saisies())
            self.au_changement()
            return bilan
        finally:
            self._synchro.release()

    def _monter(self, copie: CopieLocale, bilan: Bilan) -> None:
        while saisie := copie.suivante():
            operation = saisie.operation
            try:
                resultat = self._transmettre_operation(copie, operation)
            except (ServeurInjoignable, SessionExpiree):
                raise
            except ErreurApi as erreur:
                details = [d.message for d in erreur.details if d.message != erreur.message]
                message = " ".join([erreur.message, *details])
                if erreur.code in (None, CodeErreur.INTERNE) and erreur.suivi:
                    message += f" Code de suivi : {erreur.suivi}"
                copie.refuser(operation, message)
                continue
            copie.enregistrer_resultat(operation, resultat)
            if resultat.etat != "conflit":
                bilan.envoyees += 1
                bilan.fusionnees += resultat.etat == "fusionnee"
            if resultat.numero and operation.action is Action.CREER:
                provisoire = copie_locale.reference_provisoire(operation.id)
                bilan.numeros.append((provisoire, resultat.numero))

    def _descendre(self, copie: CopieLocale) -> None:
        while True:
            lot = super().envoyer(
                "GET",
                "/synchronisation/changements",
                Changements,
                depuis=int(copie.lire("repere") or 0),
                perimetre=copie.lire("perimetre") or "",
            )
            copie.recevoir(lot)
            if not lot.reste:
                break
        copie.terminer()


def _controler_fichier(nom: str, octets: bytes) -> None:
    if Path(nom).suffix.lower().lstrip(".") not in FORMATS:
        raise ErreurApi("Formats acceptés : " + ", ".join(FORMATS) + ".")
    if not octets:
        raise ErreurApi("Le fichier est vide.")
    if len(octets) > TAILLE_DOCUMENT:
        raise ErreurApi(f"Le fichier dépasse {TAILLE_DOCUMENT // 1024**2} Mo.")
