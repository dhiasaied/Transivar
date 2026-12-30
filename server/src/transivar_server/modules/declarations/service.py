"""Règles des déclarations."""

import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from transivar_shared.declarations import (
    CalculLecture,
    ChangementDeclaration,
    DeclarationLecture,
    DeclarationSaisie,
    HistoriqueLecture,
    LigneLecture,
    LigneSaisie,
    ResultatCalcul,
    StatutDeclaration,
    TypeDeclaration,
    ValidationCalcul,
)
from transivar_shared.dossiers import Incoterm, Sens
from transivar_shared.regles import Regime

from transivar_server.modules.declarations.calcul import Article, calculer
from transivar_server.modules.declarations.modeles import (
    Calcul,
    Declaration,
    Historique,
    Ligne,
    Tarif,
)
from transivar_server.modules.documents.service import manques
from transivar_server.modules.dossiers.modeles import Dossier, Marchandise
from transivar_server.modules.dossiers.service import (
    CONTROLES_CLOTURE,
    ajouter_evenement,
    demarrer,
)
from transivar_server.modules.regles.modeles import JeuRegles
from transivar_server.modules.regles.service import jeu_applicable, lire_contenu
from transivar_server.noyau.audit import Auteur, noter
from transivar_server.noyau.depot import (
    appliquer,
    champ_refuse,
    charger,
    introuvable,
    refus,
    verifier_version,
)
from transivar_server.noyau.modeles import maintenant

MONNAIE_LOCALE = "TND"
COPIES = ("designation", "code_ngp", "origine", "quantite", "unite", "poids_net", "valeur")
TAUX = ("taux_dd", "taux_dc", "taux_tva", "fodec", "avance")
FRET_NON_COMPRIS = {Incoterm.EXW, Incoterm.FCA, Incoterm.FAS, Incoterm.FOB}


def _auteur(session: Session) -> str:
    auteur: Auteur = session.info.get("auteur", Auteur())
    return auteur.nom


def lister(session: Session, dossier: Dossier) -> list[Declaration]:
    requete = select(Declaration).where(
        Declaration.dossier_id == dossier.id, Declaration.supprime_le.is_(None)
    )
    return list(session.scalars(requete.order_by(Declaration.cree_le, Declaration.id)))


def trouver(session: Session, dossier: Dossier, id_: UUID) -> Declaration:
    declaration = charger(session, Declaration, id_)
    if declaration.dossier_id != dossier.id:
        raise introuvable()
    return declaration


def ouvrir(session: Session, dossier: Dossier, id_: UUID, version: int) -> Declaration:
    declaration = trouver(session, dossier, id_)
    verifier_version(declaration, version)
    return declaration


def exiger_brouillon(declaration: Declaration) -> None:
    if declaration.statut is not StatutDeclaration.BROUILLON:
        raise refus("Cette déclaration n'est plus un brouillon : elle ne peut plus changer.")


def _regles(session: Session, jour: date) -> JeuRegles:
    jeu = jeu_applicable(session, jour)
    if jeu is None:
        raise champ_refuse("date_reference", "Aucune règle n'est publiée pour cette date.")
    return jeu


def _regime(jeu: JeuRegles, code: str, sens: Sens) -> Regime:
    for regime in lire_contenu(jeu).regimes:
        if regime.code == code and regime.sens is sens:
            return regime
    raise champ_refuse("regime", "Choisissez un régime de la liste.")


def _verifier(session: Session, dossier: Dossier, donnees: DeclarationSaisie) -> None:
    _regime(_regles(session, donnees.date_reference), donnees.regime, dossier.sens)
    if dossier.devise == MONNAIE_LOCALE and donnees.taux_change != 1:
        raise champ_refuse("taux_change", "Le dossier est en dinars : le taux est 1.")


def creer(session: Session, dossier: Dossier, donnees: DeclarationSaisie) -> Declaration:
    if not dossier.marchandises:
        raise refus("Ajoutez d'abord les marchandises au dossier.")
    _verifier(session, dossier, donnees)
    declaration = Declaration(
        **donnees.model_dump(), dossier_id=dossier.id, statut=StatutDeclaration.BROUILLON
    )
    session.add(declaration)
    session.flush()
    _historiser(session, declaration, date.today(), None)
    reprendre(session, dossier, declaration)
    demarrer(session, dossier)
    ajouter_evenement(session, dossier, f"{declaration.type.libelle} créée")
    session.flush()
    return declaration


def modifier(
    session: Session, dossier: Dossier, declaration: Declaration, donnees: DeclarationSaisie
) -> None:
    exiger_brouillon(declaration)
    _verifier(session, dossier, donnees)
    appliquer(declaration, donnees)


def chercher_tarif(session: Session, code: str | None, origine: str | None) -> Tarif | None:
    """Tarif le plus précis : code le plus long, puis taux de l'accord avec le pays."""
    if not code:
        return None
    prefixes = [code[:n] for n in range(8, len(code) + 1)]
    tarifs = session.scalars(
        select(Tarif).where(
            Tarif.supprime_le.is_(None),
            Tarif.code.in_(prefixes),
            or_(Tarif.origine.is_(None), Tarif.origine == origine),
        )
    )
    return max(tarifs, key=lambda t: (len(t.code), t.origine is not None), default=None)


def reprendre(session: Session, dossier: Dossier, declaration: Declaration) -> None:
    """Recopie les marchandises. Les taux restent si le code et l'origine sont les mêmes."""
    exiger_brouillon(declaration)
    lignes = {ligne.marchandise_id: ligne for ligne in declaration.lignes}
    for rang, marchandise in enumerate(dossier.marchandises, start=1):
        ligne = lignes.pop(marchandise.id, None)
        copie = {champ: getattr(marchandise, champ) for champ in COPIES}
        if ligne is None or (ligne.code_ngp, ligne.origine) != (
            marchandise.code_ngp,
            marchandise.origine,
        ):
            tarif = chercher_tarif(session, marchandise.code_ngp, marchandise.origine)
            sans_tarif = {
                "taux_dd": None,
                "taux_dc": Decimal(0),
                "taux_tva": None,
                "fodec": False,
                "avance": False,
            }
            copie |= {t: getattr(tarif, t) for t in TAUX} if tarif else sans_tarif
        if ligne is None:
            ligne = Ligne(declaration_id=declaration.id, marchandise_id=marchandise.id)
            session.add(ligne)
        for champ, valeur in (copie | {"rang": rang}).items():
            if getattr(ligne, champ) != valeur:
                setattr(ligne, champ, valeur)
    for ligne in lignes.values():
        ligne.supprime_le = maintenant()
    session.flush()


def modifier_ligne(
    session: Session, declaration: Declaration, id_: UUID, version: int, donnees: LigneSaisie
) -> None:
    exiger_brouillon(declaration)
    ligne = charger(session, Ligne, id_)
    if ligne.declaration_id != declaration.id:
        raise introuvable()
    verifier_version(ligne, version)
    appliquer(ligne, donnees)


def _a_reprendre(dossier: Dossier, declaration: Declaration) -> bool:
    if declaration.statut is not StatutDeclaration.BROUILLON:
        return False

    def valeurs(element: Marchandise | Ligne) -> tuple[Any, ...]:
        return tuple(getattr(element, champ) for champ in COPIES)

    attendues = {m.id: valeurs(m) for m in dossier.marchandises}
    return attendues != {ligne.marchandise_id: valeurs(ligne) for ligne in declaration.lignes}


def _empreinte(dossier: Dossier, declaration: Declaration, jeu: JeuRegles | None) -> str:
    entete = ("regime", "date_reference", "taux_change", "fret", "assurance", "autres_frais")
    donnees = [
        str(jeu.id if jeu else None),
        dossier.sens.value,
        dossier.incoterm,
        dossier.client.assujetti_tva,
        [_texte(getattr(declaration, c)) for c in entete],
        [
            [str(ligne.id), *(_texte(getattr(ligne, c)) for c in (*COPIES, *TAUX))]
            for ligne in declaration.lignes
        ],
    ]
    return hashlib.sha256(json.dumps(donnees).encode()).hexdigest()


def _texte(valeur: Any) -> str:
    # 1000 et 1000.000 sont la même valeur, avant et après passage par la base.
    return format(valeur.normalize(), "f") if isinstance(valeur, Decimal) else str(valeur)


def _articles(declaration: Declaration) -> list[Article]:
    obstacles, articles = [], []
    for ligne in declaration.lignes:
        if not ligne.code_ngp:
            obstacles.append(f"{ligne.designation} : code NGP absent.")
        if ligne.taux_dd is None or ligne.taux_tva is None:
            obstacles.append(f"{ligne.designation} : taux de droit de douane ou de TVA absent.")
            continue
        articles.append(
            Article(
                id=ligne.id,
                designation=ligne.designation,
                code_ngp=ligne.code_ngp or "",
                valeur=ligne.valeur,
                quantite=ligne.quantite,
                poids_net=ligne.poids_net or Decimal(0),
                taux_dd=ligne.taux_dd,
                taux_dc=ligne.taux_dc,
                taux_tva=ligne.taux_tva,
                fodec=ligne.fodec,
                avance=ligne.avance,
            )
        )
    if not obstacles and not sum(a.valeur for a in articles):
        obstacles.append("La valeur totale des marchandises est nulle.")
    if obstacles:
        raise refus("Il manque des données pour le calcul.", obstacles)
    return articles


def _avertissements(dossier: Dossier, declaration: Declaration, regime: Regime) -> list[str]:
    messages = []
    if dossier.sens is Sens.EXPORT:
        messages.append("Exportation : aucun droit ni taxe d'importation n'est calculé.")
    elif regime.suspensif:
        messages.append(
            f"{regime.libelle} : droits et taxes suspendus. Vérifiez la garantie demandée."
        )
    if dossier.sens is Sens.IMPORT:
        if dossier.incoterm in FRET_NON_COMPRIS and not declaration.fret:
            messages.append(f"Incoterm {dossier.incoterm} : le fret n'est pas dans le prix.")
        elif dossier.incoterm not in FRET_NON_COMPRIS | {None} and declaration.fret:
            messages.append(
                f"Incoterm {dossier.incoterm} : le fret est peut-être déjà dans le prix."
            )
    return messages


def lancer_calcul(session: Session, dossier: Dossier, declaration: Declaration) -> None:
    exiger_brouillon(declaration)
    if _a_reprendre(dossier, declaration):
        raise refus("Les marchandises du dossier ont changé : reprenez-les avant de calculer.")
    jeu = _regles(session, declaration.date_reference)
    regime = _regime(jeu, declaration.regime, dossier.sens)
    resultat = calculer(
        _articles(declaration),
        lire_contenu(jeu).taxes,
        declaration.taux_change,
        declaration.fret + declaration.assurance + declaration.autres_frais,
        assujetti=dossier.client.assujetti_tva,
        exigible=dossier.sens is Sens.IMPORT and not regime.suspensif,
        avertissements=_avertissements(dossier, declaration, regime),
    )
    calcul = Calcul(
        declaration_id=declaration.id,
        numero=1 + max((c.numero for c in declaration.calculs), default=0),
        auteur=_auteur(session),
        regles_id=jeu.id,
        regles_numero=jeu.numero,
        empreinte=_empreinte(dossier, declaration, jeu),
        resultat=resultat.model_dump(mode="json"),
    )
    session.add(calcul)
    apres = {"calcul": calcul.numero, "total": resultat.total}
    noter(session, "calcul", "declaration", declaration.id, apres=apres)
    session.flush()


def _dernier_a_jour(session: Session, dossier: Dossier, declaration: Declaration) -> Calcul | None:
    """Dernier calcul, seulement si les données n'ont pas changé depuis."""
    if not declaration.calculs or _a_reprendre(dossier, declaration):
        return None
    dernier = declaration.calculs[0]
    jeu = jeu_applicable(session, declaration.date_reference)
    return dernier if dernier.empreinte == _empreinte(dossier, declaration, jeu) else None


def valider_calcul(
    session: Session, dossier: Dossier, declaration: Declaration, demande: ValidationCalcul
) -> None:
    exiger_brouillon(declaration)
    calcul = _dernier_a_jour(session, dossier, declaration)
    if calcul is None or calcul.numero != demande.calcul:
        raise refus("Les données ont changé depuis ce calcul : relancez-le.")
    if calcul.valide_le:
        return
    incertaines = ResultatCalcul.model_validate(calcul.resultat).regles_a_verifier
    if incertaines and not demande.regles_acceptees:
        raise refus("Ce calcul utilise des règles à vérifier. Confirmez-les.", incertaines)
    calcul.valide_le, calcul.valide_par = maintenant(), _auteur(session)
    apres = {"calcul": calcul.numero, "regles_a_verifier": incertaines}
    noter(session, "validation_calcul", "declaration", declaration.id, apres=apres)
    ajouter_evenement(session, dossier, f"Calcul des droits et taxes n° {calcul.numero} validé")


def _historiser(
    session: Session, declaration: Declaration, date_effet: date, motif: str | None
) -> None:
    session.add(
        Historique(
            declaration_id=declaration.id,
            statut=declaration.statut,
            date_effet=date_effet,
            auteur=_auteur(session),
            motif=motif,
        )
    )


def _controler_depot(
    session: Session, dossier: Dossier, declaration: Declaration, demande: ChangementDeclaration
) -> str:
    """Renvoie la note de dérogation, vide si rien ne manque."""
    if not demande.numero:
        raise champ_refuse("numero", "Indiquez le numéro attribué par la douane.")
    if not declaration.bureau:
        raise refus("Indiquez d'abord le bureau de douane dans la déclaration.")
    calcul = _dernier_a_jour(session, dossier, declaration)
    if calcul is None or not calcul.valide_le:
        raise refus("Validez d'abord un calcul à jour des droits et taxes.")
    absentes = manques(session, dossier, avant_depot=True)
    if absentes and not demande.motif:
        raise refus("Il manque des pièces. Fournissez-les ou indiquez un motif.", absentes)
    return " par dérogation. " + " ".join(absentes) if absentes else ""


def changer_statut(
    session: Session, dossier: Dossier, declaration: Declaration, demande: ChangementDeclaration
) -> None:
    s = StatutDeclaration
    ancien, nouveau = declaration.statut, demande.statut
    if nouveau not in ancien.suivants:
        raise refus(f"Passage impossible de « {ancien.libelle} » à « {nouveau.libelle} ».")
    if demande.date_effet > date.today():
        raise champ_refuse("date_effet", "Cette date est dans le futur.")
    precedente = max((h.date_effet for h in declaration.historique[1:]), default=None)
    if precedente and demande.date_effet < precedente:
        raise champ_refuse("date_effet", f"L'étape précédente date du {precedente:%d/%m/%Y}.")
    if nouveau in (s.LITIGE, s.ANNULEE) and not demande.motif:
        raise champ_refuse("motif", "Indiquez un motif.")
    suite = ""
    if nouveau is s.DEPOSEE:
        suite = _controler_depot(session, dossier, declaration, demande)
    if (ancien, nouveau) == (s.LIQUIDEE, s.BAE) and Decimal(
        declaration.calculs[0].resultat["total"]
    ) > 0:
        raise refus("Des droits et taxes sont dus : enregistrez d'abord le paiement.")
    declaration.statut = nouveau
    if demande.numero:
        declaration.numero = demande.numero
    if demande.couloir:
        declaration.couloir = demande.couloir
    _historiser(session, declaration, demande.date_effet, demande.motif)
    nom = f"Déclaration {declaration.numero}" if declaration.numero else "Déclaration"
    texte = f"{nom} : {nouveau.libelle}{suite}"
    if demande.motif:
        texte += f"\nMotif : {demande.motif}"
    ajouter_evenement(session, dossier, texte)
    session.flush()


def lecture(session: Session, dossier: Dossier, declaration: Declaration) -> DeclarationLecture:
    session.flush()
    session.refresh(declaration)
    a_jour = _dernier_a_jour(session, dossier, declaration)
    brouillon = declaration.statut is StatutDeclaration.BROUILLON
    colonnes = {
        champ: getattr(declaration, champ)
        for champ in DeclarationLecture.model_fields
        if champ not in ("lignes", "calculs", "historique", "a_reprendre")
    }
    return DeclarationLecture(
        **colonnes,
        lignes=[LigneLecture.model_validate(ligne) for ligne in declaration.lignes],
        calculs=[
            CalculLecture(
                numero=c.numero,
                calcule_le=c.calcule_le,
                auteur=c.auteur,
                regles_numero=c.regles_numero,
                resultat=ResultatCalcul.model_validate(c.resultat),
                valide_le=c.valide_le,
                valide_par=c.valide_par,
                perime=brouillon and c is not a_jour,
            )
            for c in declaration.calculs
        ],
        historique=[HistoriqueLecture.model_validate(h) for h in declaration.historique],
        a_reprendre=_a_reprendre(dossier, declaration),
    )


def _controler_cloture(session: Session, dossier: Dossier) -> list[str]:
    actives = [d for d in lister(session, dossier) if d.statut is not StatutDeclaration.ANNULEE]
    types = {d.type for d in actives}
    if types == {TypeDeclaration.DAE}:
        return ["Demande d'enlèvement à régulariser par une déclaration en détail."]
    return []


CONTROLES_CLOTURE.append(_controler_cloture)
