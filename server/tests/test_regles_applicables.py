"""Les règles applicables sont lues une fois par transaction, sans jamais être périmées."""

from datetime import date

from sqlalchemy import event
from sqlalchemy.orm import Session
from transivar_server.modules.regles.modeles import JeuRegles
from transivar_server.modules.regles.service import jeu_applicable
from transivar_server.noyau.modeles import maintenant

JOUR = date(2031, 1, 1)


def nouveau_jeu(numero: int) -> JeuRegles:
    return JeuRegles(
        pays="TN",
        numero=numero,
        libelle="Essai",
        debut=JOUR,
        publie_le=maintenant(),
        contenu={},
    )


def test_une_seule_lecture_par_transaction(moteur):
    lectures = []

    def compter(*arguments):
        lectures.append(arguments[2])

    with Session(moteur) as session:
        event.listen(moteur, "before_cursor_execute", compter)
        try:
            premier = jeu_applicable(session, JOUR)
            assert jeu_applicable(session, JOUR) is premier
        finally:
            event.remove(moteur, "before_cursor_execute", compter)
        assert len(lectures) == 1


def test_publication_visible_dans_la_meme_transaction(moteur):
    with Session(moteur) as session:
        avant = jeu_applicable(session, JOUR)
        jeu = nouveau_jeu(901)
        session.add(jeu)
        session.flush()
        assert jeu_applicable(session, JOUR) is jeu
        session.rollback()
        assert jeu_applicable(session, JOUR).id == avant.id


def test_annulation_partielle(moteur):
    with Session(moteur) as session:
        avant = jeu_applicable(session, JOUR)
        point = session.begin_nested()
        session.add(nouveau_jeu(902))
        session.flush()
        assert jeu_applicable(session, JOUR).numero == 902
        point.rollback()
        assert jeu_applicable(session, JOUR) is avant
        session.rollback()
