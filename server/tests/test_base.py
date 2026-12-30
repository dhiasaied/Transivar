import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError
from transivar_server.commandes import migrer
from transivar_server.modules.agences.demo import AGENCES, creer_agences
from transivar_server.modules.agences.modeles import Agence
from transivar_server.noyau.migrations import configuration_alembic, structure_a_jour
from transivar_server.noyau.modeles import maintenant

pytestmark = pytest.mark.usefixtures("proprietaire")


def agence(code="TUN"):
    return Agence(code=code, nom="Agence", ville="Radès")


def test_migrations_conformes_aux_modeles(configuration):
    command.check(configuration_alembic())


def test_migration_reversible(configuration, moteur):
    command.downgrade(configuration_alembic(), "base")
    with moteur.connect() as connexion, pytest.raises(ProgrammingError):
        connexion.execute(text("SELECT * FROM agence"))
    # Remet aussi les règles de départ, que les autres tests utilisent.
    migrer()
    with moteur.connect() as connexion:
        assert structure_a_jour(connexion)


def test_colonnes_communes_et_version(moteur):
    with Session(moteur) as session:
        nouvelle = agence()
        session.add(nouvelle)
        session.commit()
        assert (nouvelle.version, nouvelle.supprime_le) == (1, None)
        creation = nouvelle.modifie_le
        assert creation.tzinfo is not None
        nouvelle.ville = "Sfax"
        session.commit()
        assert nouvelle.version == 2
        assert nouvelle.modifie_le > creation


def test_ecriture_concurrente_detectee(moteur):
    with Session(moteur) as session:
        session.add(agence())
        session.commit()
    with Session(moteur) as premier, Session(moteur) as second:
        a = premier.scalars(select(Agence)).one()
        b = second.scalars(select(Agence)).one()
        a.ville = "Sousse"
        premier.commit()
        b.ville = "Bizerte"
        with pytest.raises(StaleDataError):
            second.commit()


def test_code_unique_parmi_les_agences_actives(moteur):
    with Session(moteur) as session:
        ancienne = agence()
        session.add(ancienne)
        session.commit()
        session.add(agence())
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        ancienne.supprime_le = maintenant()
        session.commit()
        session.add(agence())
        session.commit()


def test_format_du_code_controle_par_la_base(moteur):
    with Session(moteur) as session:
        session.add(agence("tun 1"))
        with pytest.raises(IntegrityError):
            session.commit()


@pytest.mark.parametrize("requete", ["DELETE FROM agence", "DROP TABLE agence", "TRUNCATE agence"])
def test_compte_applicatif_ne_peut_rien_effacer(moteur, requete):
    with moteur.connect() as connexion, pytest.raises(ProgrammingError):
        connexion.execute(text(requete))


def test_demonstration_repetable(moteur):
    with Session(moteur) as session:
        assert creer_agences(session) == len(AGENCES)
        session.commit()
        assert creer_agences(session) == 0
