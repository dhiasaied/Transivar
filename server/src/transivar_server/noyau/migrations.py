"""Comparaison entre la structure de la base et celle attendue par le code."""

from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection

DOSSIER = Path(__file__).parent.parent / "migrations"


def configuration_alembic() -> Config:
    configuration = Config()
    configuration.set_main_option("script_location", str(DOSSIER).replace("%", "%%"))
    configuration.set_main_option("path_separator", "os")
    return configuration


@lru_cache
def revisions_attendues() -> frozenset[str]:
    return frozenset(ScriptDirectory.from_config(configuration_alembic()).get_heads())


def structure_a_jour(connexion: Connection) -> bool:
    actuelles = MigrationContext.configure(connexion).get_current_heads()
    return frozenset(actuelles) == revisions_attendues()
