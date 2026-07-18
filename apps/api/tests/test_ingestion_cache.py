import duckdb

from app.database import SCHEMA_SQL
from app.ingestion.dossier import bootstrap_dossier


def test_unchanged_dossier_reuses_serialized_result(tmp_path):
    connection = duckdb.connect(":memory:")
    connection.execute(SCHEMA_SQL)
    events = []

    first = bootstrap_dossier(
        connection,
        tmp_path,
        dossier_id="cache-test",
        name="Cache test",
    )
    second = bootstrap_dossier(
        connection,
        tmp_path,
        dossier_id="cache-test",
        name="Cache test",
        progress=lambda stage, percent, message, metrics: events.append(
            (stage, percent, message, metrics)
        ),
    )

    assert first["cached"] is False
    assert second["cached"] is True
    assert second["dossier_id"] == "cache-test"
    assert [event[0] for event in events] == [
        "file_upload",
        "file_mapping",
        "entities_extracting",
        "sub_entities",
        "building_profiles",
        "profile_enrichment",
    ]
    assert events[-1][1] == 100
