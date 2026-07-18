import csv
import hashlib
import json
import re
from collections.abc import Callable
from datetime import datetime, time
from decimal import Decimal
from fnmatch import fnmatch
from pathlib import Path
from zipfile import ZipFile

import duckdb
import pyarrow as pa
from openpyxl import load_workbook

from app.detectors.cutoff import detect_cutoff
from app.detectors.fictitious_vendor import detect_fictitious_vendor
from app.detectors.journal_entry_testing import detect_journal_entry_testing
from app.detectors.payment_splitting import detect_payment_splitting
from app.detectors.questionable_capitalization import detect_questionable_capitalization


SUPPORTED_SUFFIXES = {".txt", ".csv", ".xlsx", ".pdf", ".docx", ".xml"}
# Bump whenever ingestion or detector logic changes so cached dossiers rebuild.
PIPELINE_VERSION = "3"
ProgressCallback = Callable[[str, int, str, dict[str, int]], None]


def _noop_progress(_: str, __: int, ___: str, ____: dict[str, int]) -> None:
    pass


def _bulk_insert(
    connection: duckdb.DuckDBPyConnection,
    temp_name: str,
    table_name: str,
    columns: list[str],
    rows: list[list[object]],
) -> None:
    if not rows:
        return
    arrow_table = pa.table(
        {column: [row[index] for row in rows] for index, column in enumerate(columns)}
    )
    connection.register(temp_name, arrow_table)
    try:
        column_list = ", ".join(columns)
        connection.execute(
            f"INSERT OR REPLACE INTO {table_name} ({column_list}) "
            f"SELECT {column_list} FROM {temp_name}"
        )
    finally:
        connection.unregister(temp_name)


def dossier_fingerprint(root: Path) -> str:
    """Stable content key used to avoid rebuilding an unchanged dossier."""
    digest = hashlib.sha256()
    digest.update(PIPELINE_VERSION.encode("ascii"))
    digest.update(b"\0")
    paths = sorted(
        path for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
    )
    for path in paths:
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(path.stat().st_size).encode("ascii"))
        digest.update(b"\0")
        digest.update(_sha256(path).encode("ascii"))
    return digest.hexdigest()


def _decode_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "iso-8859-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Unable to decode {path}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file_handle:
        for chunk in iter(lambda: file_handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _decimal(value: str) -> Decimal:
    normalized = value.strip().replace(".", "").replace(",", ".")
    return Decimal(normalized or "0")


def _date(value: str):
    normalized = value.strip()
    for date_format in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(normalized, date_format).date()
        except ValueError:
            continue
    raise ValueError(
        f"Invalid date {normalized!r}; expected DD.MM.YYYY, YYYY-MM-DD or DD/MM/YYYY"
    )


def _time(value: str) -> time | None:
    normalized = value.strip()
    if not normalized:
        return None
    try:
        return time.fromisoformat(normalized)
    except ValueError:
        return None


def _find_file(root: Path, pattern: str) -> Path | None:
    matches = sorted(
        path
        for path in root.rglob("*")
        if path.is_file() and fnmatch(path.name.lower(), pattern)
    )
    return matches[0] if matches else None


def _register_document(
    connection: duckdb.DuckDBPyConnection,
    dossier_id: str,
    root: Path,
    path: Path,
) -> tuple[str, str, str]:
    relative_path = path.relative_to(root).as_posix()
    file_hash = _sha256(path)
    document_id = f"{dossier_id}:{relative_path}"
    source_type = path.suffix.lower().lstrip(".")
    connection.execute(
        """
        INSERT INTO source_documents (
            document_id, dossier_id, source_file, source_type, file_hash, size_bytes
        ) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (document_id) DO UPDATE SET
            dossier_id = excluded.dossier_id,
            source_file = excluded.source_file,
            source_type = excluded.source_type,
            file_hash = excluded.file_hash,
            size_bytes = excluded.size_bytes
        """,
        [document_id, dossier_id, relative_path, source_type, file_hash, path.stat().st_size],
    )
    return document_id, file_hash, relative_path


def _insert_source_line(
    connection: duckdb.DuckDBPyConnection,
    dossier_id: str,
    source_id: str,
    document_id: str,
    relative_path: str,
    source_type: str,
    line_number: int,
    passage: str,
    file_hash: str,
) -> None:
    connection.execute(
        """
        INSERT OR REPLACE INTO source_locations (
            source_id, dossier_id, document_id, source_file, source_type,
            line_number, passage, file_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            source_id,
            dossier_id,
            document_id,
            relative_path,
            source_type,
            line_number,
            passage,
            file_hash,
        ],
    )


def _ingest_vendors(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "lieferanten.txt")
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    loaded = 0
    for line_number, raw_line in enumerate(_decode_text(path).splitlines(), start=1):
        if not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";", quotechar='"'))
        if len(columns) < 7:
            continue
        vendor_id, vat_id, vendor_name = columns[0], columns[1], columns[6]
        source_id = f"vendor:{vendor_id}"
        _insert_source_line(
            connection, dossier_id, source_id, document_id, relative_path,
            "txt", line_number, raw_line, file_hash,
        )
        connection.execute(
            """
            INSERT OR REPLACE INTO vendors (
                dossier_id, vendor_id, vendor_name, vat_id, source_id
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [dossier_id, vendor_id, vendor_name, vat_id or None, source_id],
        )
        loaded += 1
    return loaded


def _ingest_payments(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "sachkontobuchungen.txt")
    vendor_ids = {
        row[0]
        for row in connection.execute(
            "SELECT vendor_id FROM vendors WHERE dossier_id = ?", [dossier_id]
        ).fetchall()
    }
    rows = []
    if path is not None:
        _register_document(connection, dossier_id, root, path)
        for line_number, raw_line in enumerate(_decode_text(path).splitlines(), start=1):
            if not raw_line.strip():
                continue
            columns = next(csv.reader([raw_line], delimiter=";", quotechar='"'))
            if len(columns) != 24:
                continue

            account = columns[0]
            booking_type = columns[4]
            is_credit = columns[6]
            if booking_type != "Zahlung" or "-" not in account or is_credit != "Nein":
                continue

            vendor_id = account.split("-", 1)[1]
            if vendor_id not in vendor_ids:
                continue
            source_id = f"gl:{line_number}"
            reference = columns[19] or columns[14] or None

            rows.append(
                [
                    source_id,
                    dossier_id,
                    vendor_id,
                    _date(columns[11]),
                    _decimal(columns[7]),
                    columns[8],
                    reference,
                    columns[12] or None,
                    columns[20] or None,
                    columns[22] or None,
                    source_id,
                ]
            )
    if not rows:
        # D365-style exports carry no "Zahlung" lines in the general ledger;
        # the creditor payment population lives in the vendor ledger instead
        # (BUCHUNGSART "Payment"). Fall back to that file.
        rows = _payments_from_vendor_ledger(connection, dossier_id, root, vendor_ids)
    _bulk_insert(
        connection,
        "_payment_import",
        "payments",
        [
            "payment_id", "dossier_id", "vendor_id", "payment_date", "amount_eur",
            "currency", "reference", "document_number", "user_id", "entry_time", "source_id",
        ],
        rows,
    )
    return len(rows)


def _payments_from_vendor_ledger(
    connection, dossier_id: str, root: Path, vendor_ids: set[str]
) -> list[list[object]]:
    path = _find_file(root, "lieferantenbuchungen.txt")
    if path is None:
        return []
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    source_rows = []
    rows = []
    for line_number, raw_line in enumerate(_decode_text(path).splitlines(), start=1):
        if not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";", quotechar='"'))
        if len(columns) < 12:
            continue
        booking_kind = columns[11].strip()
        if booking_kind not in {"Payment", "Zahlung"}:
            continue
        vendor_id = columns[0]
        if vendor_id not in vendor_ids:
            continue
        amount = _decimal(columns[6])
        if amount <= 0:
            continue  # only outgoing cash movements (debit side)
        source_id = f"vlp:{line_number}"
        source_rows.append(
            [
                source_id, dossier_id, document_id, relative_path, "txt",
                line_number, raw_line, file_hash,
            ]
        )
        rows.append(
            [
                source_id,
                dossier_id,
                vendor_id,
                _date(columns[2]),
                amount,
                columns[7] or "EUR",
                columns[9] or None,
                columns[1] or None,
                None,
                None,
                source_id,
            ]
        )
    _bulk_insert(
        connection,
        "_payment_source_import",
        "source_locations",
        [
            "source_id", "dossier_id", "document_id", "source_file",
            "source_type", "line_number", "passage", "file_hash",
        ],
        source_rows,
    )
    return rows


def _ingest_vendor_ledger(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "lieferantenbuchungen.txt")
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    source_rows = []
    ledger_rows = []
    for line_number, raw_line in enumerate(_decode_text(path).splitlines(), start=1):
        if not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";", quotechar='"'))
        if len(columns) < 9:
            continue
        source_id = f"vl:{line_number}"
        source_rows.append(
            [
                source_id, dossier_id, document_id, relative_path, "txt",
                line_number, raw_line, file_hash,
            ]
        )
        ledger_rows.append(
            [
                source_id,
                dossier_id,
                columns[0],
                columns[1] or None,
                _date(columns[2]),
                columns[5] or None,
                _decimal(columns[6]),
                columns[7],
                source_id,
            ]
        )
    _bulk_insert(
        connection,
        "_vendor_ledger_source_import",
        "source_locations",
        [
            "source_id", "dossier_id", "document_id", "source_file",
            "source_type", "line_number", "passage", "file_hash",
        ],
        source_rows,
    )
    _bulk_insert(
        connection,
        "_vendor_ledger_import",
        "vendor_ledger_entries",
        [
            "entry_id", "dossier_id", "vendor_id", "document_number", "booking_date",
            "entry_text", "amount_eur", "currency", "source_id",
        ],
        ledger_rows,
    )
    return len(ledger_rows)


def _ingest_customers(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "kunden.txt")
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    loaded = 0
    for line_number, raw_line in enumerate(_decode_text(path).splitlines(), start=1):
        if not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";", quotechar='"'))
        if len(columns) < 7:
            continue
        customer_id, vat_id, customer_name = columns[0], columns[1], columns[6]
        source_id = f"customer:{customer_id}"
        _insert_source_line(
            connection, dossier_id, source_id, document_id, relative_path,
            "txt", line_number, raw_line, file_hash,
        )
        connection.execute(
            """
            INSERT OR REPLACE INTO customers (
                dossier_id, customer_id, customer_name, vat_id, source_id
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [dossier_id, customer_id, customer_name, vat_id or None, source_id],
        )
        loaded += 1
    return loaded


def _ingest_customer_ledger(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "kundenbuchungen.txt")
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    source_rows = []
    ledger_rows = []
    for line_number, raw_line in enumerate(_decode_text(path).splitlines(), start=1):
        if not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";", quotechar='"'))
        if len(columns) < 9:
            continue
        source_id = f"cl:{line_number}"
        source_rows.append(
            [
                source_id, dossier_id, document_id, relative_path, "txt",
                line_number, raw_line, file_hash,
            ]
        )
        ledger_rows.append(
            [
                source_id,
                dossier_id,
                columns[0],
                columns[1] or None,
                _date(columns[2]),
                columns[5] or None,
                _decimal(columns[6]),
                columns[7] or "EUR",
                columns[11].strip() or None if len(columns) > 11 else None,
                columns[9] or None,
                source_id,
            ]
        )
    _bulk_insert(
        connection,
        "_customer_ledger_source_import",
        "source_locations",
        [
            "source_id", "dossier_id", "document_id", "source_file",
            "source_type", "line_number", "passage", "file_hash",
        ],
        source_rows,
    )
    _bulk_insert(
        connection,
        "_customer_ledger_import",
        "customer_ledger_entries",
        [
            "entry_id", "dossier_id", "customer_id", "document_number", "booking_date",
            "entry_text", "amount_eur", "currency", "entry_type", "settled_document",
            "source_id",
        ],
        ledger_rows,
    )
    return len(ledger_rows)


def _ingest_journal_releases(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "freigabe-log*.csv")
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    lines = _decode_text(path).splitlines()
    if not lines:
        return 0
    header = [column.strip().upper() for column in next(csv.reader([lines[0]], delimiter=";"))]
    if "ERFASSUNGSNUMMER" not in header:
        return 0
    index = {name: position for position, name in enumerate(header)}

    def value(columns: list[str], name: str) -> str:
        position = index.get(name)
        if position is None or position >= len(columns):
            return ""
        return columns[position].strip()

    loaded = 0
    for line_number, raw_line in enumerate(lines[1:], start=2):
        if not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";"))
        entry_number = value(columns, "ERFASSUNGSNUMMER")
        if not entry_number:
            continue
        source_id = f"freigabe:{entry_number}"
        _insert_source_line(
            connection, dossier_id, source_id, document_id, relative_path,
            "csv", line_number, raw_line, file_hash,
        )
        entered_date = value(columns, "ERFASST_AM")
        approval_date = value(columns, "FREIGABEDATUM")
        total_raw = value(columns, "SUMME_ABS_EUR")
        line_count_raw = value(columns, "ANZAHL_ZEILEN")
        connection.execute(
            """
            INSERT OR REPLACE INTO journal_releases (
                dossier_id, entry_number, journal_name, line_count, total_abs_eur,
                created_by, entered_date, entered_time, approved_by, approval_date,
                status, source_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                dossier_id,
                entry_number,
                value(columns, "JOURNALNAME") or None,
                int(line_count_raw) if line_count_raw.isdigit() else None,
                _decimal(total_raw) if total_raw else None,
                value(columns, "ERSTELLER") or None,
                _date(entered_date) if entered_date else None,
                _time(value(columns, "ERFASST_UM")),
                value(columns, "FREIGEBER") or None,
                _date(approval_date) if approval_date else None,
                value(columns, "FREIGABESTATUS") or None,
                source_id,
            ],
        )
        loaded += 1
    return loaded


def _ingest_goods_receipts(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "wareneingangsliste*.csv")
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    source_rows = []
    receipt_rows = []
    for line_number, raw_line in enumerate(_decode_text(path).splitlines(), start=1):
        if line_number == 1 or not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";"))
        if len(columns) < 7:
            continue
        source_id = f"we:{line_number}"
        source_rows.append(
            [
                source_id, dossier_id, document_id, relative_path, "csv",
                line_number, raw_line, file_hash,
            ]
        )
        receipt_rows.append(
            [
                source_id,
                dossier_id,
                columns[0],
                _date(columns[1]),
                columns[2] or None,
                columns[3],
                columns[4] or None,
                _decimal(columns[5]),
                columns[6] or None,
                source_id,
            ]
        )
    _bulk_insert(
        connection,
        "_receipt_source_import",
        "source_locations",
        [
            "source_id", "dossier_id", "document_id", "source_file",
            "source_type", "line_number", "passage", "file_hash",
        ],
        source_rows,
    )
    _bulk_insert(
        connection,
        "_receipt_import",
        "goods_receipts",
        [
            "receipt_id", "dossier_id", "receipt_number", "receipt_date",
            "invoice_number", "vendor_id", "vendor_name", "amount_eur", "note", "source_id",
        ],
        receipt_rows,
    )
    return len(receipt_rows)


def _ingest_master_data_changes(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "stammdatenaenderungen*.csv")
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    loaded = 0
    for line_number, raw_line in enumerate(_decode_text(path).splitlines(), start=1):
        if line_number == 1 or not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";"))
        if len(columns) < 10:
            continue
        source_id = f"mdc:{line_number}"
        _insert_source_line(
            connection, dossier_id, source_id, document_id, relative_path,
            "csv", line_number, raw_line, file_hash,
        )
        connection.execute(
            """
            INSERT OR REPLACE INTO master_data_changes (
                change_id, dossier_id, change_date, record_type, account_id, account_name,
                field, old_value, new_value, changed_by, approved_by, approved, source_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                source_id,
                dossier_id,
                _date(columns[0]),
                columns[1],
                columns[2],
                columns[3] or None,
                columns[4],
                columns[5] or None,
                columns[6] or None,
                columns[7] or None,
                columns[8] or None,
                columns[9].strip().lower() in {"ja", "yes", "true"},
                source_id,
            ],
        )
        loaded += 1
    return loaded


# Header labels seen across export variants, normalized to lowercase.
_PERMISSION_COLUMNS = {
    "can_post": ("buchen",),
    "can_release_journal": ("journal freigeben",),
    "can_run_payments": ("zahlungslauf",),
    "can_create_vendor": ("stammdaten/kreditor anlegen", "stammdaten ändern", "stammdaten aendern"),
    "can_manage_periods": ("perioden", "perioden öffnen/schließen", "perioden oeffnen/schliessen"),
    "is_sysadmin": ("systemadmin",),
    "is_management": ("management",),
}


def _ingest_user_permissions(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "berechtigungsauswertung*.xlsx")
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    workbook = load_workbook(path, read_only=True, data_only=True)
    sheet = workbook.worksheets[0]
    loaded = 0
    header_index: dict[str, int] | None = None
    for row in sheet.iter_rows():
        values = [str(cell.value).strip() if cell.value is not None else "" for cell in row]
        if header_index is None:
            if values and values[0].lower() in {"benutzer", "user", "benutzerkennung"}:
                header_index = {value.lower(): position for position, value in enumerate(values) if value}
            continue
        if not values[0]:
            continue
        row_number = row[0].row
        source_id = f"perm:{values[0]}"
        passage = " | ".join(value for value in values if value)
        connection.execute(
            """
            INSERT OR REPLACE INTO source_locations (
                source_id, dossier_id, document_id, source_file, source_type,
                sheet, cell, row_number, passage, file_hash
            ) VALUES (?, ?, ?, ?, 'xlsx', ?, ?, ?, ?, ?)
            """,
            [
                source_id,
                dossier_id,
                document_id,
                relative_path,
                sheet.title,
                f"A{row_number}",
                row_number,
                passage,
                file_hash,
            ],
        )

        def flag(field: str) -> bool:
            for label in _PERMISSION_COLUMNS[field]:
                position = header_index.get(label)
                if position is not None and position < len(values):
                    return values[position].strip().lower() in {"x", "ja", "yes", "true"}
            return False

        department_position = header_index.get("abteilung", 1)
        note_position = header_index.get("bemerkung")
        connection.execute(
            """
            INSERT OR REPLACE INTO user_permissions (
                dossier_id, user_id, department, can_post, can_release_journal,
                can_run_payments, can_create_vendor, can_manage_periods,
                is_sysadmin, is_management, note, source_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                dossier_id,
                values[0],
                values[department_position] or None if department_position < len(values) else None,
                flag("can_post"),
                flag("can_release_journal"),
                flag("can_run_payments"),
                flag("can_create_vendor"),
                flag("can_manage_periods"),
                flag("is_sysadmin"),
                flag("is_management"),
                (
                    values[note_position] or None
                    if note_position is not None and note_position < len(values)
                    else None
                ),
                source_id,
            ],
        )
        loaded += 1
    workbook.close()
    return loaded


def _ingest_assets(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "anlagen.txt")
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    loaded = 0
    for line_number, raw_line in enumerate(_decode_text(path).splitlines(), start=1):
        if not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";", quotechar='"'))
        if len(columns) < 4:
            continue
        source_id = f"asset:{columns[0]}"
        _insert_source_line(
            connection, dossier_id, source_id, document_id, relative_path,
            "txt", line_number, raw_line, file_hash,
        )
        connection.execute(
            """
            INSERT OR REPLACE INTO assets (
                dossier_id, asset_id, asset_name, asset_class, asset_type, status, source_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                dossier_id,
                columns[0],
                columns[1],
                columns[2] or None,
                columns[3] or None,
                columns[8] if len(columns) > 8 else None,
                source_id,
            ],
        )
        loaded += 1
    return loaded


def _ingest_asset_bookings(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "anlagenbuchungen.txt")
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    loaded = 0
    for line_number, raw_line in enumerate(_decode_text(path).splitlines(), start=1):
        if not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";", quotechar='"'))
        if len(columns) < 9:
            continue
        source_id = f"ab:{line_number}"
        _insert_source_line(
            connection, dossier_id, source_id, document_id, relative_path,
            "txt", line_number, raw_line, file_hash,
        )
        connection.execute(
            """
            INSERT OR REPLACE INTO asset_bookings (
                booking_id, dossier_id, asset_or_class, booking_date, document_number,
                amount_eur, booking_type, asset_class, source_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                source_id,
                dossier_id,
                columns[0],
                _date(columns[1]),
                columns[2] or None,
                _decimal(columns[3]),
                columns[6] or None,
                columns[8] or None,
                source_id,
            ],
        )
        loaded += 1
    return loaded


def _ingest_subsequent_invoices(connection, dossier_id: str, root: Path) -> int:
    path = (
        _find_file(root, "fakturajournal*januar*2026*kreditoren*.csv")
        or _find_file(root, "fakturajournal*januar*2026*.csv")
        or _find_file(root, "fakturajournal*folgeperiode*.csv")
        or _find_file(root, "fakturajournal*.csv")
    )
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    lines = _decode_text(path).splitlines()
    if not lines:
        return 0
    header = next(csv.reader([lines[0]], delimiter=";"))
    header_indexes = {
        re.sub(
            r"[^A-Z0-9]+",
            "_",
            column.strip().upper().replace("Ä", "AE").replace("Ö", "OE").replace("Ü", "UE"),
        ).strip("_"): index
        for index, column in enumerate(header)
    }

    def required_column(*names: str) -> int:
        for name in names:
            if name in header_indexes:
                return header_indexes[name]
        raise ValueError(
            f"{relative_path} is missing required column {' or '.join(names)}"
        )

    def optional_column(*names: str) -> int | None:
        return next((header_indexes[name] for name in names if name in header_indexes), None)

    invoice_number_index = required_column("RECHNUNGSNUMMER")
    kind_index = optional_column("ART")
    vendor_id_index = required_column("KREDITOR", "DEBITOR")
    vendor_name_index = optional_column("KREDITORNAME", "DEBITORNAME")
    invoice_date_index = required_column("FAKTURADATUM", "RECHNUNGSDATUM")
    service_date_index = required_column("LEISTUNGSDATUM")
    amount_index = required_column("BETRAG_EUR", "BETRAG")
    currency_index = optional_column("WAEHRUNG")
    note_index = optional_column("BEMERKUNG", "NOTIZ")
    required_indexes = (
        invoice_number_index,
        vendor_id_index,
        invoice_date_index,
        service_date_index,
        amount_index,
    )
    loaded = 0
    for line_number, raw_line in enumerate(lines[1:], start=2):
        if not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";"))
        if len(columns) <= max(required_indexes):
            continue

        def value(index: int | None) -> str | None:
            if index is None or index >= len(columns):
                return None
            return columns[index].strip() or None

        source_id = f"fj:{line_number}"
        _insert_source_line(
            connection, dossier_id, source_id, document_id, relative_path,
            "csv", line_number, raw_line, file_hash,
        )
        connection.execute(
            """
            INSERT OR REPLACE INTO subsequent_invoices (
                invoice_id, dossier_id, invoice_number, kind, vendor_id, vendor_name,
                invoice_date, service_date, amount_eur, currency, note, source_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                source_id,
                dossier_id,
                value(invoice_number_index),
                value(kind_index),
                value(vendor_id_index),
                value(vendor_name_index),
                _date(columns[invoice_date_index]),
                _date(columns[service_date_index]),
                _decimal(columns[amount_index]),
                value(currency_index),
                value(note_index),
                source_id,
            ],
        )
        loaded += 1
    return loaded


def _ingest_gl_lines(connection, dossier_id: str, root: Path) -> int:
    path = _find_file(root, "sachkontobuchungen.txt")
    if path is None:
        return 0
    document_id, file_hash, relative_path = _register_document(connection, dossier_id, root, path)
    source_rows = []
    gl_rows = []
    for line_number, raw_line in enumerate(_decode_text(path).splitlines(), start=1):
        if not raw_line.strip():
            continue
        columns = next(csv.reader([raw_line], delimiter=";", quotechar='"'))
        if len(columns) != 24:
            continue
        source_id = f"gl:{line_number}"
        source_rows.append(
            [
                source_id, dossier_id, document_id, relative_path, "txt",
                line_number, raw_line, file_hash,
            ]
        )
        gl_rows.append(
            [
                source_id,
                dossier_id,
                columns[0],
                columns[1] or None,
                columns[4] or None,
                columns[6].strip().lower() == "ja",
                _decimal(columns[7]),
                columns[8] or None,
                columns[10] or None,
                _date(columns[11]) if columns[11].strip() else None,
                columns[12] or None,
                columns[19] or None,
                columns[20] or None,
                str(columns[18]).strip() or None,
                _date(columns[21]) if columns[21].strip() else None,
                _time(columns[22]),
                columns[23].strip().lower() == "ja",
                source_id,
            ]
        )
    if source_rows:
        _bulk_insert(
            connection,
            "_gl_source_import",
            "source_locations",
            [
                "source_id", "dossier_id", "document_id", "source_file",
                "source_type", "line_number", "passage", "file_hash",
            ],
            source_rows,
        )
        _bulk_insert(
            connection,
            "_gl_import",
            "gl_lines",
            [
                "line_id", "dossier_id", "account", "period", "booking_type",
                "is_credit", "amount_eur", "currency", "entry_text", "booking_date",
                "document_number", "reference", "user_id", "entry_number",
                "entry_date", "entry_time", "is_locked", "source_id",
            ],
            gl_rows,
        )
    return len(gl_rows)


def _extract_policy_paragraphs(path: Path) -> list[str]:
    with ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    paragraphs: list[str] = []
    for paragraph_xml in re.findall(r"<w:p(?:\s[^>]*)?>(.*?)</w:p>", xml, flags=re.DOTALL):
        text = "".join(re.findall(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", paragraph_xml, flags=re.DOTALL))
        if text.strip():
            paragraphs.append(text.strip())
    return paragraphs


# Audit-policy figures recognized inside docx working papers. Each entry maps a
# control type to (regex, control_id); the first capture group is the amount.
_POLICY_AMOUNT_RULES = {
    "JET_MATERIALITY": (
        re.compile(
            r"(?:Gesamtwesentlichkeit|Wesentlichkeit\s*\(Gesamtabschluss\))\s*:?\s*"
            r"([\d.]+(?:,\d+)?)\s*EUR"
        ),
        "jet-materiality",
    ),
    "JET_PERFORMANCE_MATERIALITY": (
        re.compile(r"Toleranzwesentlichkeit\s*:?\s*([\d.]+(?:,\d+)?)\s*EUR"),
        "jet-performance-materiality",
    ),
    "JET_DE_MINIMIS": (
        re.compile(r"Nichtaufgriffsgrenze\s+JET\s*:?\s*([\d.]+(?:,\d+)?)\s*EUR"),
        "jet-de-minimis",
    ),
}
_LOCK_DATE_PATTERN = re.compile(r"Sperrdatum\s+(\d{2}\.\d{2}\.\d{4})")


def _store_policy_rule(
    connection,
    dossier_id: str,
    path_info: tuple[str, str, str],
    control_id: str,
    control_type: str,
    threshold: Decimal | None,
    paragraph_number: int,
    paragraph: str,
) -> None:
    document_id, file_hash, relative_path = path_info
    source_id = f"policy:{control_id}"
    connection.execute(
        """
        INSERT OR REPLACE INTO source_locations (
            source_id, dossier_id, document_id, source_file, source_type,
            paragraph_number, passage, file_hash
        ) VALUES (?, ?, ?, ?, 'docx', ?, ?, ?)
        """,
        [source_id, dossier_id, document_id, relative_path, paragraph_number, paragraph, file_hash],
    )
    connection.execute(
        """
        INSERT OR REPLACE INTO control_rules (
            control_id, dossier_id, control_type, threshold_eur, description, source_id
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        [control_id, dossier_id, control_type, threshold, paragraph, source_id],
    )


def _ingest_payment_control(connection, dossier_id: str, root: Path) -> Decimal | None:
    payment_pattern = re.compile(r"ab\s+([\d.]+(?:,\d+)?)\s*EUR", re.IGNORECASE)
    payment_threshold: Decimal | None = None
    found: set[str] = set()
    candidates = sorted(
        path for path in root.rglob("*") if path.is_file() and path.suffix.lower() == ".docx"
    )
    for path in candidates:
        try:
            paragraphs = _extract_policy_paragraphs(path)
        except (KeyError, ValueError, OSError):
            continue
        path_info: tuple[str, str, str] | None = None
        for paragraph_number, paragraph in enumerate(paragraphs, start=1):
            if payment_threshold is None and "Zahlungsfreigaben" in paragraph:
                match = payment_pattern.search(paragraph)
                if match:
                    path_info = path_info or _register_document(connection, dossier_id, root, path)
                    payment_threshold = _decimal(match.group(1))
                    _store_policy_rule(
                        connection, dossier_id, path_info, "payment-second-approval",
                        "PAYMENT_SECOND_APPROVAL", payment_threshold,
                        paragraph_number, paragraph,
                    )
            for control_type, (pattern, control_id) in _POLICY_AMOUNT_RULES.items():
                if control_type in found:
                    continue
                match = pattern.search(paragraph)
                if match:
                    path_info = path_info or _register_document(connection, dossier_id, root, path)
                    found.add(control_type)
                    _store_policy_rule(
                        connection, dossier_id, path_info, control_id, control_type,
                        _decimal(match.group(1)), paragraph_number, paragraph,
                    )
            if "POSTING_LOCK_DATE" not in found:
                match = _LOCK_DATE_PATTERN.search(paragraph)
                if match:
                    path_info = path_info or _register_document(connection, dossier_id, root, path)
                    found.add("POSTING_LOCK_DATE")
                    _store_policy_rule(
                        connection, dossier_id, path_info, "posting-lock-date",
                        "POSTING_LOCK_DATE", None, paragraph_number, paragraph,
                    )
    return payment_threshold


def bootstrap_dossier(
    connection: duckdb.DuckDBPyConnection,
    root: Path,
    *,
    dossier_id: str,
    name: str,
    progress: ProgressCallback | None = None,
) -> dict[str, object]:
    if not root.exists():
        raise FileNotFoundError(f"Dossier folder does not exist: {root}")

    report = progress or _noop_progress
    report("file_upload", 8, "Files received and integrity checked", {})
    fingerprint = dossier_fingerprint(root)
    cached = connection.execute(
        """
        SELECT c.dossier_id, c.result_json
        FROM ingestion_cache c
        WHERE c.fingerprint = ?
          AND c.dossier_id = (
              SELECT dossier_id FROM dossiers ORDER BY created_at DESC LIMIT 1
          )
        """,
        [fingerprint],
    ).fetchone()
    if cached:
        result = json.loads(cached[1])
        connection.execute(
            "UPDATE dossiers SET created_at = current_timestamp WHERE dossier_id = ?",
            [cached[0]],
        )
        for stage, percent, detail in (
            ("file_mapping", 25, "Reused the existing file map"),
            ("entities_extracting", 45, "Reused serialized entities"),
            ("sub_entities", 62, "Reused linked sub-entities"),
            ("building_profiles", 82, "Reused generated profiles"),
            ("profile_enrichment", 100, "Cached dossier is ready"),
        ):
            report(stage, percent, detail, {"cache_hits": 1})
        result["cached"] = True
        return result

    report("file_mapping", 16, "Mapping supported files and provenance", {})
    for table in (
        "findings",
        "candidates",
        "control_rules",
        "payments",
        "vendor_ledger_entries",
        "customer_ledger_entries",
        "journal_releases",
        "goods_receipts",
        "master_data_changes",
        "user_permissions",
        "assets",
        "asset_bookings",
        "subsequent_invoices",
        "gl_lines",
        "vendors",
        "customers",
        "source_locations",
        "source_documents",
    ):
        connection.execute(f"DELETE FROM {table} WHERE dossier_id = ?", [dossier_id])
    connection.execute("DELETE FROM dossiers WHERE dossier_id = ?", [dossier_id])
    connection.execute(
        "INSERT INTO dossiers (dossier_id, name, source_path) VALUES (?, ?, ?)",
        [dossier_id, name, str(root)],
    )

    report("entities_extracting", 30, "Extracting vendors and payment entities", {})
    vendors_loaded = _ingest_vendors(connection, dossier_id, root)
    payments_loaded = _ingest_payments(connection, dossier_id, root)
    approval_threshold = _ingest_payment_control(connection, dossier_id, root)
    report(
        "entities_extracting", 47, "Core entities extracted",
        {"vendors": vendors_loaded, "payments": payments_loaded},
    )
    report("sub_entities", 52, "Linking ledgers, controls, assets and permissions", {})
    _ingest_vendor_ledger(connection, dossier_id, root)
    _ingest_customers(connection, dossier_id, root)
    _ingest_customer_ledger(connection, dossier_id, root)
    _ingest_journal_releases(connection, dossier_id, root)
    _ingest_goods_receipts(connection, dossier_id, root)
    _ingest_master_data_changes(connection, dossier_id, root)
    _ingest_user_permissions(connection, dossier_id, root)
    _ingest_assets(connection, dossier_id, root)
    _ingest_asset_bookings(connection, dossier_id, root)
    _ingest_subsequent_invoices(connection, dossier_id, root)
    _ingest_gl_lines(connection, dossier_id, root)
    # Ledger-sourced payments carry no user; enrich them from the matching
    # general-ledger document once both tables are loaded.
    connection.execute(
        """
        UPDATE payments SET user_id = enriched.user_id, entry_time = enriched.entry_time
        FROM (
            SELECT dossier_id, document_number,
                   any_value(user_id) AS user_id, any_value(entry_time) AS entry_time
            FROM gl_lines
            WHERE dossier_id = ? AND user_id IS NOT NULL
            GROUP BY dossier_id, document_number
        ) AS enriched
        WHERE payments.dossier_id = enriched.dossier_id
          AND payments.user_id IS NULL
          AND payments.document_number = enriched.document_number
        """,
        [dossier_id],
    )
    report("sub_entities", 68, "Sub-entities linked to source evidence", {})

    # Register the remaining source documents for inventory/provenance.
    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES:
            _register_document(connection, dossier_id, root, path)

    report("building_profiles", 74, "Running deterministic detectors", {})
    candidates_created = detect_payment_splitting(connection, dossier_id)
    candidates_created += detect_fictitious_vendor(connection, dossier_id)
    candidates_created += detect_questionable_capitalization(connection, dossier_id)
    candidates_created += detect_cutoff(connection, dossier_id)
    candidates_created += detect_journal_entry_testing(connection, dossier_id)
    documents_loaded = connection.execute(
        "SELECT count(*) FROM source_documents WHERE dossier_id = ?",
        [dossier_id],
    ).fetchone()[0]

    report(
        "building_profiles", 88, "Risk profiles built",
        {"candidates": candidates_created},
    )
    report("profile_enrichment", 94, "Serializing reusable dossier results", {})
    result = {
        "dossier_id": dossier_id,
        "documents_loaded": documents_loaded,
        "vendors_loaded": vendors_loaded,
        "payments_loaded": payments_loaded,
        "candidates_created": candidates_created,
        "approval_threshold_eur": approval_threshold,
        "cached": False,
    }
    connection.execute(
        """
        INSERT OR REPLACE INTO ingestion_cache (fingerprint, dossier_id, result_json)
        VALUES (?, ?, ?)
        """,
        [fingerprint, dossier_id, json.dumps(result, default=str)],
    )
    report(
        "profile_enrichment", 100, "Profiles enriched and dossier ready",
        {"documents": documents_loaded, "candidates": candidates_created},
    )
    return result
