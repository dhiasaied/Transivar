"""Prépare une migration à partir des modèles : uv run python outils/migration.py 0002 acces"""

import re
import sys
from pathlib import Path

from alembic import command
from transivar_server.noyau.migrations import configuration_alembic


def simplifier(contenu: str) -> str:
    """Une migration ne dépend ni du code de l'application ni des listes de valeurs."""
    contenu = re.sub(
        r"transivar_server\.[\w.]+\.TexteChiffre\([^)]*\)", "sa.LargeBinary()", contenu
    )
    contenu = re.sub(r"sa\.Enum\([^)]*length=(\d+)\)", r"sa.String(\1)", contenu)
    contenu = re.sub(r"\n +# ###[^\n]*", "", contenu)
    return (
        contenu.replace("postgresql.JSONB(none_as_null=True, astext_type=sa.Text())", "JSONB()")
        .replace(
            "from sqlalchemy.dialects import postgresql",
            "from sqlalchemy.dialects.postgresql import JSONB",
        )
        .replace("postgresql.JSONB(astext_type=sa.Text())", "JSONB()")
    )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    numero, nom = sys.argv[1:]
    # À relire et compléter : droits d'accès, données, déclencheurs.
    script = command.revision(configuration_alembic(), nom, autogenerate=True, rev_id=numero)
    chemin = Path(script.path)  # type: ignore[union-attr]
    chemin.write_text(simplifier(chemin.read_text(encoding="utf-8")), encoding="utf-8")
