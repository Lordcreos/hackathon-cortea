import duckdb

from app.database import SCHEMA_SQL
from app.ingestion.dossier import (
    _date,
    _ingest_gl_lines,
    _ingest_journal_releases,
    _ingest_payments,
    _ingest_subsequent_invoices,
    _time as _ingest_time,
)


def _connection(tmp_path):
    connection = duckdb.connect(":memory:")
    connection.execute(SCHEMA_SQL)
    connection.execute(
        "INSERT INTO dossiers (dossier_id, name, source_path) VALUES ('formats', 'Formats', ?)",
        [str(tmp_path)],
    )
    return connection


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
    connection = _connection(tmp_path)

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


def test_payment_import_falls_back_to_d365_vendor_ledger(tmp_path):
    creditors = tmp_path / "Kreditoren"
    creditors.mkdir()
    (creditors / "Lieferantenbuchungen.txt").write_text(
        '"300061";"VPAY007158";13.01.2025;"";01.01.2025;"";'
        '403871,32;"EUR";403871,32;"VPAY007158";13.01.2025;"Payment";"Yes"\n'
        '"300061";"PI037335";01.01.2025;"";01.01.2025;"";'
        '-1660,05;"EUR";-1660,05;"VPAY007158";13.01.2025;"Purch";"Yes"\n',
        encoding="utf-8",
    )
    connection = _connection(tmp_path)
    connection.execute(
        "INSERT INTO vendors VALUES ('formats', '300061', 'Vendor GmbH', NULL, 'vendor:300061')"
    )

    assert _ingest_payments(connection, "formats", tmp_path) == 1
    row = connection.execute(
        """
        SELECT vendor_id, payment_date, amount_eur, reference, document_number, source_id
        FROM payments
        """
    ).fetchone()
    assert row[:2] == ("300061", _date("13.01.2025"))
    assert str(row[2]) == "403871.32"
    assert row[3:] == ("VPAY007158", "VPAY007158", "vlp:1")


def test_gl_and_release_import_map_d365_journal_fields(tmp_path):
    ledger = tmp_path / "Sachkonten"
    supporting = tmp_path / "Begleitdokumente"
    ledger.mkdir()
    supporting.mkdir()
    columns = [
        "260000------10",
        "Periode 12",
        "5664400018",
        "Vortrag",
        "Erstellte Journale",
        "Nein",
        "Nein",
        "3000000,00",
        "EUR",
        "3000000,00",
        "Darlehen lt. GF",
        "30.12.2025",
        "GJ001399",
        "",
        "",
        "Aktuell",
        "",
        "",
        "5641596001",
        "",
        "BSP-U09",
        "30.12.2025",
        "22:47:12",
        "Ja",
    ]
    (ledger / "Sachkontobuchungen.txt").write_text(
        ";".join(f'"{value}"' for value in columns) + "\n",
        encoding="utf-8",
    )
    (supporting / "Freigabe-Log_Journale_2025.csv").write_text(
        "ERFASSUNGSNUMMER;JOURNALNAME;ANZAHL_ZEILEN;SUMME_ABS_EUR;ERSTELLER;"
        "ERFASST_AM;ERFASST_UM;FREIGEBER;FREIGABEDATUM;FREIGABESTATUS\n"
        "5641596001;GL-596001;2;6000000,00;BSP-U09;30.12.2025;22:47:12;;;"
        "GEBUCHT OHNE FREIGABE\n",
        encoding="utf-8",
    )
    connection = _connection(tmp_path)

    assert _ingest_gl_lines(connection, "formats", tmp_path) == 1
    assert _ingest_journal_releases(connection, "formats", tmp_path) == 1
    gl_row = connection.execute(
        """
        SELECT booking_type, document_number, user_id, entry_number,
               entry_date, entry_time, is_locked
        FROM gl_lines
        """
    ).fetchone()
    assert gl_row == (
        "Erstellte Journale",
        "GJ001399",
        "BSP-U09",
        "5641596001",
        _date("30.12.2025"),
        _ingest_time("22:47:12"),
        True,
    )
    release_row = connection.execute(
        "SELECT created_by, status, approved_by FROM journal_releases"
    ).fetchone()
    assert release_row == ("BSP-U09", "GEBUCHT OHNE FREIGABE", None)
