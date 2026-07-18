from pathlib import Path

import duckdb

from app.ingestion.dossier import bootstrap_dossier


DOSSIER_ID = "practice"


def bootstrap_practice_dossier(
    connection: duckdb.DuckDBPyConnection,
    root: Path,
) -> dict[str, object]:
    return bootstrap_dossier(
        connection, root, dossier_id=DOSSIER_ID, name="Cortea practice dossier"
    )
