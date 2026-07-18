from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

import duckdb

from app.config import get_settings


WRITE_LOCK = RLock()
_INITIALIZED_PATHS: set[Path] = set()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS dossiers (
    dossier_id VARCHAR PRIMARY KEY,
    name VARCHAR NOT NULL,
    source_path VARCHAR NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT current_timestamp
);

CREATE TABLE IF NOT EXISTS source_documents (
    document_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    source_file VARCHAR NOT NULL,
    source_type VARCHAR NOT NULL,
    file_hash VARCHAR NOT NULL,
    size_bytes BIGINT NOT NULL,
    UNIQUE(dossier_id, source_file)
);

CREATE TABLE IF NOT EXISTS source_locations (
    source_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    document_id VARCHAR NOT NULL,
    source_file VARCHAR NOT NULL,
    source_type VARCHAR NOT NULL,
    page INTEGER,
    sheet VARCHAR,
    cell VARCHAR,
    row_number INTEGER,
    line_number INTEGER,
    paragraph_number INTEGER,
    passage VARCHAR NOT NULL,
    file_hash VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS vendors (
    dossier_id VARCHAR NOT NULL,
    vendor_id VARCHAR NOT NULL,
    vendor_name VARCHAR NOT NULL,
    vat_id VARCHAR,
    source_id VARCHAR NOT NULL,
    PRIMARY KEY(dossier_id, vendor_id)
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    vendor_id VARCHAR NOT NULL,
    payment_date DATE NOT NULL,
    amount_eur DECIMAL(18,2) NOT NULL,
    currency VARCHAR NOT NULL,
    reference VARCHAR,
    document_number VARCHAR,
    user_id VARCHAR,
    entry_time TIME,
    source_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS vendor_ledger_entries (
    entry_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    vendor_id VARCHAR NOT NULL,
    document_number VARCHAR,
    booking_date DATE NOT NULL,
    entry_text VARCHAR,
    amount_eur DECIMAL(18,2) NOT NULL,
    currency VARCHAR NOT NULL,
    source_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS goods_receipts (
    receipt_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    receipt_number VARCHAR NOT NULL,
    receipt_date DATE NOT NULL,
    invoice_number VARCHAR,
    vendor_id VARCHAR NOT NULL,
    vendor_name VARCHAR,
    amount_eur DECIMAL(18,2) NOT NULL,
    note VARCHAR,
    source_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS master_data_changes (
    change_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    change_date DATE NOT NULL,
    record_type VARCHAR NOT NULL,
    account_id VARCHAR NOT NULL,
    account_name VARCHAR,
    field VARCHAR NOT NULL,
    old_value VARCHAR,
    new_value VARCHAR,
    changed_by VARCHAR,
    approved_by VARCHAR,
    approved BOOLEAN,
    source_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS user_permissions (
    dossier_id VARCHAR NOT NULL,
    user_id VARCHAR NOT NULL,
    department VARCHAR,
    can_post BOOLEAN NOT NULL DEFAULT FALSE,
    can_release_journal BOOLEAN NOT NULL DEFAULT FALSE,
    can_run_payments BOOLEAN NOT NULL DEFAULT FALSE,
    can_create_vendor BOOLEAN NOT NULL DEFAULT FALSE,
    can_manage_periods BOOLEAN NOT NULL DEFAULT FALSE,
    is_sysadmin BOOLEAN NOT NULL DEFAULT FALSE,
    is_management BOOLEAN NOT NULL DEFAULT FALSE,
    note VARCHAR,
    source_id VARCHAR NOT NULL,
    PRIMARY KEY(dossier_id, user_id)
);

CREATE TABLE IF NOT EXISTS assets (
    dossier_id VARCHAR NOT NULL,
    asset_id VARCHAR NOT NULL,
    asset_name VARCHAR NOT NULL,
    asset_class VARCHAR,
    asset_type VARCHAR,
    status VARCHAR,
    source_id VARCHAR NOT NULL,
    PRIMARY KEY(dossier_id, asset_id)
);

CREATE TABLE IF NOT EXISTS asset_bookings (
    booking_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    asset_or_class VARCHAR NOT NULL,
    booking_date DATE NOT NULL,
    document_number VARCHAR,
    amount_eur DECIMAL(18,2) NOT NULL,
    booking_type VARCHAR NOT NULL,
    asset_class VARCHAR,
    source_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS subsequent_invoices (
    invoice_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    invoice_number VARCHAR NOT NULL,
    kind VARCHAR,
    vendor_id VARCHAR NOT NULL,
    vendor_name VARCHAR,
    invoice_date DATE NOT NULL,
    service_date DATE NOT NULL,
    amount_eur DECIMAL(18,2) NOT NULL,
    currency VARCHAR,
    note VARCHAR,
    source_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS gl_lines (
    line_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    account VARCHAR NOT NULL,
    period VARCHAR,
    booking_type VARCHAR,
    is_credit BOOLEAN,
    amount_eur DECIMAL(18,2) NOT NULL,
    currency VARCHAR,
    entry_text VARCHAR,
    booking_date DATE,
    document_number VARCHAR,
    reference VARCHAR,
    user_id VARCHAR,
    entry_number VARCHAR,
    entry_date DATE,
    entry_time TIME,
    is_locked BOOLEAN,
    source_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    dossier_id VARCHAR NOT NULL,
    customer_id VARCHAR NOT NULL,
    customer_name VARCHAR NOT NULL,
    vat_id VARCHAR,
    source_id VARCHAR NOT NULL,
    PRIMARY KEY(dossier_id, customer_id)
);

CREATE TABLE IF NOT EXISTS customer_ledger_entries (
    entry_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    customer_id VARCHAR NOT NULL,
    document_number VARCHAR,
    booking_date DATE NOT NULL,
    entry_text VARCHAR,
    amount_eur DECIMAL(18,2) NOT NULL,
    currency VARCHAR NOT NULL,
    entry_type VARCHAR,
    settled_document VARCHAR,
    source_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS journal_releases (
    dossier_id VARCHAR NOT NULL,
    entry_number VARCHAR NOT NULL,
    journal_name VARCHAR,
    line_count INTEGER,
    total_abs_eur DECIMAL(18,2),
    created_by VARCHAR,
    entered_date DATE,
    entered_time TIME,
    approved_by VARCHAR,
    approval_date DATE,
    status VARCHAR,
    source_id VARCHAR NOT NULL,
    PRIMARY KEY(dossier_id, entry_number)
);

CREATE TABLE IF NOT EXISTS control_rules (
    control_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    control_type VARCHAR NOT NULL,
    threshold_eur DECIMAL(18,2),
    description VARCHAR NOT NULL,
    source_id VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS candidates (
    candidate_id VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    detector VARCHAR NOT NULL,
    title VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    risk VARCHAR NOT NULL,
    entity_type VARCHAR NOT NULL,
    entity_id VARCHAR NOT NULL,
    event_date DATE,
    rule_ids_json VARCHAR NOT NULL,
    evidence_ids_json VARCHAR NOT NULL,
    calculated_values_json VARCHAR NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT current_timestamp
);

CREATE TABLE IF NOT EXISTS findings (
    finding_id VARCHAR PRIMARY KEY,
    candidate_id VARCHAR NOT NULL,
    dossier_id VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    risk VARCHAR NOT NULL,
    finding_json VARCHAR NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT current_timestamp
);

CREATE TABLE IF NOT EXISTS ingestion_cache (
    fingerprint VARCHAR PRIMARY KEY,
    dossier_id VARCHAR NOT NULL,
    result_json VARCHAR NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT current_timestamp
);
"""


def _database_path() -> Path:
    path = get_settings().audit_db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


# Columns added after the first release; bring existing database files up to date.
MIGRATIONS = (
    "ALTER TABLE gl_lines ADD COLUMN IF NOT EXISTS entry_number VARCHAR",
    "ALTER TABLE gl_lines ADD COLUMN IF NOT EXISTS entry_date DATE",
    "ALTER TABLE gl_lines ADD COLUMN IF NOT EXISTS entry_time TIME",
    "ALTER TABLE gl_lines ADD COLUMN IF NOT EXISTS is_locked BOOLEAN",
)


def initialize_database() -> None:
    path = _database_path().resolve()
    with WRITE_LOCK:
        if path in _INITIALIZED_PATHS and path.exists():
            return
        with duckdb.connect(str(path)) as connection:
            connection.execute(SCHEMA_SQL)
            for migration in MIGRATIONS:
                connection.execute(migration)
        _INITIALIZED_PATHS.add(path)


@contextmanager
def database_connection(*, read_only: bool = False) -> Iterator[duckdb.DuckDBPyConnection]:
    # DuckDB rejects simultaneous connections to the same file when one is
    # read-only and another is read/write. FastAPI executes sync handlers in a
    # thread pool, so dashboard requests can overlap with each other or with a
    # dossier bootstrap. Use one connection configuration and serialize access
    # to keep the embedded database deterministic.
    initialize_database()
    with WRITE_LOCK:
        connection = duckdb.connect(str(_database_path()))
        try:
            if not read_only:
                connection.begin()
            yield connection
            if not read_only:
                connection.commit()
        except Exception:
            if not read_only:
                connection.rollback()
            raise
        finally:
            connection.close()
