import duckdb

from app.database import SCHEMA_SQL
from app.ingestion.dossier import _date, _ingest_subsequent_invoices


def test_subsequent_invoice_import_prefers_january_journal_and_maps_headers(tmp_path):
    documents = tmp_path / "Begleitdokumente"
    documents.mkdir()
    (documents / "Fakturajournal_2025_erweitert.csv").write_text(
        "RECHNUNGSNUMMER;ART;DEBITOR;DEBITORNAME;KUNDENGRUPPE;"
        "FAKTURADATUM;LEISTUNGSDATUM;BETRAG_EUR;WAEHRUNG;BEMERKUNG\n"
        "SI-2025;Rechnung;800004;Example GmbH;C-DOM;08.01.2025;"
        "08.01.2025;100,00;EUR;Annual journal\n",
        encoding="utf-8",
    )
    (documents / "Fakturajournal_Januar_2026.csv").write_text(
        "RECHNUNGSNUMMER;ART;DEBITOR;DEBITORNAME;FAKTURADATUM;"
        "LEISTUNGSDATUM;BETRAG_EUR;WAEHRUNG;BEMERKUNG\n"
        "SI-2026;Rechnung;800062;January GmbH;02.01.2026;31.12.2025;"
        "5890,77;EUR;Subsequent invoice\n",
        encoding="utf-8",
    )
    connection = duckdb.connect(":memory:")
    connection.execute(SCHEMA_SQL)
    connection.execute(
        "INSERT INTO dossiers (dossier_id, name, source_path) VALUES ('formats', 'Formats', ?)",
        [str(tmp_path)],
    )

    loaded = _ingest_subsequent_invoices(connection, "formats", tmp_path)

    assert loaded == 1
    imported = connection.execute(
        """
        SELECT invoice_number, vendor_id, invoice_date, service_date, amount_eur
        FROM subsequent_invoices
        """
    ).fetchone()
    assert imported[:4] == (
        "SI-2026",
        "800062",
        _date("02.01.2026"),
        _date("31.12.2025"),
    )
    assert str(imported[4]) == "5890.77"


def test_date_parser_accepts_supported_export_formats():
    assert str(_date("31.12.2025")) == "2025-12-31"
    assert str(_date("2025-12-31")) == "2025-12-31"
    assert str(_date("31/12/2025")) == "2025-12-31"
