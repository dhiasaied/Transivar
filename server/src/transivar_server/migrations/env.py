"""Exécution des migrations avec le compte propriétaire de la base."""

import transivar_server.modules.tables  # noqa: F401  # enregistre toutes les tables
from alembic import context
from sqlalchemy import create_engine, pool, text
from transivar_server.config import lire_configuration
from transivar_server.noyau.modeles import Base

# Empêche deux serveurs de migrer la base en même temps.
VERROU_MIGRATION = 7_246_001


def executer() -> None:
    adresse = lire_configuration().base_migration_url
    if adresse is None:
        raise RuntimeError("TRANSIVAR_BASE_MIGRATION_URL est nécessaire pour migrer la base.")
    moteur = create_engine(adresse.get_secret_value(), poolclass=pool.NullPool)
    with moteur.connect() as connexion:
        context.configure(connection=connexion, target_metadata=Base.metadata)
        with context.begin_transaction():
            connexion.execute(text("SELECT pg_advisory_xact_lock(:v)"), {"v": VERROU_MIGRATION})
            context.run_migrations()


executer()
