import duckdb

from app.contracts import Evidence


def fetch_evidence(
    connection: duckdb.DuckDBPyConnection,
    source_ids: list[str],
) -> dict[str, Evidence]:
    evidence: dict[str, Evidence] = {}
    for source_id in source_ids:
        row = connection.execute(
            """
            SELECT source_id, dossier_id, source_file, source_type, page, sheet,
                   cell, row_number, line_number, paragraph_number, passage, file_hash
            FROM source_locations WHERE source_id = ?
            """,
            [source_id],
        ).fetchone()
        if row:
            evidence[row[0]] = Evidence(
                source_id=row[0],
                dossier_id=row[1],
                source_file=row[2],
                source_type=row[3],
                page=row[4],
                sheet=row[5],
                cell=row[6],
                row_number=row[7],
                line_number=row[8],
                paragraph_number=row[9],
                passage=row[10],
                file_hash=row[11],
            )
    return evidence
