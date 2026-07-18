import json
import re
from datetime import date, time, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

import duckdb


DETECTOR_NAME = "journal_entry_testing"

# Fallback when the audit-planning paper does not state a JET de-minimis.
DEFAULT_DE_MINIMIS = Decimal("50000")
BATCH_USERS = {"admin", "batch", "system"}
MANUAL_ORIGIN = "erstellte journale"
OPENING_ORIGIN = "vortrag"

# Rule weights follow the K1-K7 selection criteria of the JET working paper.
WEIGHT = {
    "NIGHT_TIME_ENTRY": 3,
    "WEEKEND_ENTRY": 1,
    "BOOKED_WITHOUT_RELEASE": 2,
    "SELF_APPROVED_JOURNAL": 2,
    "POSTED_AFTER_LOCK_DATE": 3,
    "BACKDATED_ENTRY": 2,
    "MANAGEMENT_MANUAL_POSTING": 1,
    "ROUND_AMOUNT": 1,
    "YEAR_END_WINDOW": 1,
    "ABOVE_MATERIALITY": 2,
    "ABOVE_PERFORMANCE_MATERIALITY": 1,
}

RULE_LABELS = {
    "NIGHT_TIME_ENTRY": "posted outside business hours",
    "WEEKEND_ENTRY": "posted on a weekend",
    "BOOKED_WITHOUT_RELEASE": "booked without journal release",
    "SELF_APPROVED_JOURNAL": "creator approved own journal",
    "POSTED_AFTER_LOCK_DATE": "entered after the posting lock date",
    "BACKDATED_ENTRY": "backdated by more than 14 days",
    "MANAGEMENT_MANUAL_POSTING": "manual posting by management user",
    "ROUND_AMOUNT": "round amount",
    "YEAR_END_WINDOW": "year-end window posting",
    "ABOVE_MATERIALITY": "above overall materiality",
    "ABOVE_PERFORMANCE_MATERIALITY": "above performance materiality",
}

_DATE_PATTERN = re.compile(r"Sperrdatum\s+(\d{2})\.(\d{2})\.(\d{4})")


def _thresholds(connection, dossier_id: str) -> dict[str, Decimal | None]:
    rows = connection.execute(
        """
        SELECT control_type, threshold_eur, description
        FROM control_rules
        WHERE dossier_id = ?
          AND control_type IN (
              'JET_DE_MINIMIS', 'JET_MATERIALITY',
              'JET_PERFORMANCE_MATERIALITY', 'POSTING_LOCK_DATE'
          )
        """,
        [dossier_id],
    ).fetchall()
    values: dict[str, Decimal | None] = {
        "de_minimis": DEFAULT_DE_MINIMIS,
        "materiality": None,
        "performance_materiality": None,
        "lock_date": None,
    }
    for control_type, threshold, description in rows:
        if control_type == "JET_DE_MINIMIS" and threshold is not None:
            values["de_minimis"] = Decimal(str(threshold))
        elif control_type == "JET_MATERIALITY" and threshold is not None:
            values["materiality"] = Decimal(str(threshold))
        elif control_type == "JET_PERFORMANCE_MATERIALITY" and threshold is not None:
            values["performance_materiality"] = Decimal(str(threshold))
        elif control_type == "POSTING_LOCK_DATE":
            match = _DATE_PATTERN.search(description or "")
            if match:
                day, month, year = (int(part) for part in match.groups())
                values["lock_date"] = date(year, month, day)
    return values


def detect_journal_entry_testing(
    connection: duckdb.DuckDBPyConnection,
    dossier_id: str,
) -> int:
    year_end_row = connection.execute(
        "SELECT max(booking_date) FROM gl_lines WHERE dossier_id = ?",
        [dossier_id],
    ).fetchone()
    year_end = year_end_row[0] if year_end_row else None

    connection.execute(
        "DELETE FROM candidates WHERE dossier_id = ? AND detector = ?",
        [dossier_id, DETECTOR_NAME],
    )
    if year_end is None:
        return 0

    thresholds = _thresholds(connection, dossier_id)
    de_minimis = thresholds["de_minimis"]
    materiality = thresholds["materiality"]
    performance_materiality = thresholds["performance_materiality"]
    lock_date = thresholds["lock_date"]

    management_users = {
        row[0]
        for row in connection.execute(
            "SELECT user_id FROM user_permissions WHERE dossier_id = ? AND is_management",
            [dossier_id],
        ).fetchall()
    }
    releases = {
        row[0]: row
        for row in connection.execute(
            """
            SELECT entry_number, status, created_by, approved_by, source_id
            FROM journal_releases WHERE dossier_id = ?
            """,
            [dossier_id],
        ).fetchall()
    }

    groups = connection.execute(
        """
        WITH journal_groups AS (
            SELECT
                coalesce(nullif(document_number, ''), entry_number, line_id) AS journal_key,
                list(DISTINCT entry_number)
                    FILTER (WHERE entry_number IS NOT NULL) AS entry_numbers,
                list(DISTINCT user_id) FILTER (WHERE user_id IS NOT NULL) AS users,
                list(DISTINCT lower(coalesce(booking_type, ''))) AS origins,
                min(booking_date) AS first_booking,
                max(booking_date) AS last_booking,
                max(entry_date) AS entry_date,
                min(entry_time) AS first_time,
                max(entry_time) AS last_time,
                sum(CASE WHEN NOT coalesce(is_credit, FALSE) THEN amount_eur ELSE 0 END)
                    AS gross_debit_eur,
                count(*) AS line_count,
                (list(source_id ORDER BY abs(amount_eur) DESC))[1:12] AS source_ids,
                (list(coalesce(nullif(entry_text, ''), '')
                    ORDER BY abs(amount_eur) DESC))[1] AS top_entry_text
            FROM gl_lines
            WHERE dossier_id = ?
            GROUP BY 1
            HAVING sum(
                CASE WHEN NOT coalesce(is_credit, FALSE) THEN amount_eur ELSE 0 END
            ) >= ?
        ),
        customer_links AS (
            SELECT
                document_number AS journal_key,
                list(DISTINCT customer_id) AS customer_ids,
                (list(source_id ORDER BY source_id))[1:12] AS customer_source_ids
            FROM customer_ledger_entries
            WHERE dossier_id = ? AND document_number IS NOT NULL
            GROUP BY document_number
        )
        SELECT journal_groups.*, customer_links.customer_ids,
               customer_links.customer_source_ids
        FROM journal_groups
        LEFT JOIN customer_links USING (journal_key)
        """,
        [dossier_id, de_minimis, dossier_id],
    ).fetchall()

    customer_master_sources = {
        customer_id: source_id
        for customer_id, source_id in connection.execute(
            "SELECT customer_id, source_id FROM customers WHERE dossier_id = ?",
            [dossier_id],
        ).fetchall()
    }

    created = 0
    for (
        journal_key,
        entry_numbers,
        users,
        origins,
        first_booking,
        last_booking,
        entry_date,
        first_time,
        last_time,
        gross_debit_eur,
        line_count,
        source_ids,
        top_entry_text,
        customer_ids,
        customer_source_ids,
    ) in groups:
        users = users or []
        origins = origins or []
        entry_numbers = entry_numbers or []
        if OPENING_ORIGIN in origins:
            continue  # opening-balance layer, not a testable journal entry
        is_batch = bool(users) and all(user.lower() in BATCH_USERS for user in users)
        is_manual = MANUAL_ORIGIN in origins
        gross = Decimal(str(gross_debit_eur))

        rule_ids: list[str] = []
        customer_ids = customer_ids or []
        evidence_ids = list(source_ids or []) + list(customer_source_ids or [])
        evidence_ids.extend(
            customer_master_sources[customer_id]
            for customer_id in customer_ids
            if customer_id in customer_master_sources
        )

        if not is_batch:
            if (
                (first_time is not None and first_time < time(6))
                or (last_time is not None and last_time > time(20))
            ):
                rule_ids.append("NIGHT_TIME_ENTRY")
            if entry_date is not None and entry_date.weekday() >= 5:
                rule_ids.append("WEEKEND_ENTRY")

        release = next(
            (releases[number] for number in entry_numbers if number in releases), None
        )
        if release is not None:
            _, status, created_by, approved_by, release_source_id = release
            status_upper = (status or "").upper()
            if "OHNE FREIGABE" in status_upper:
                rule_ids.append("BOOKED_WITHOUT_RELEASE")
                evidence_ids.append(release_source_id)
            elif "ERSTELLER=FREIGEBER" in status_upper.replace(" ", "") or (
                created_by is not None and created_by == approved_by
            ):
                rule_ids.append("SELF_APPROVED_JOURNAL")
                evidence_ids.append(release_source_id)

        if (
            lock_date is not None
            and entry_date is not None
            and entry_date > lock_date
            and last_booking is not None
            and last_booking <= year_end
        ):
            rule_ids.append("POSTED_AFTER_LOCK_DATE")
            evidence_ids.append("policy:posting-lock-date")
        elif (
            entry_date is not None
            and first_booking is not None
            and (entry_date - first_booking) > timedelta(days=14)
        ):
            rule_ids.append("BACKDATED_ENTRY")

        if is_manual and any(user in management_users for user in users):
            rule_ids.append("MANAGEMENT_MANUAL_POSTING")
        if is_manual and gross % Decimal("10000") == 0:
            rule_ids.append("ROUND_AMOUNT")
        in_year_end_window = (
            last_booking is not None and last_booking >= year_end - timedelta(days=2)
        )
        if in_year_end_window:
            rule_ids.append("YEAR_END_WINDOW")
            # K7 combines the year-end window with a material earnings effect;
            # materiality by itself is not an exception criterion.
            if materiality is not None and gross >= materiality:
                rule_ids.append("ABOVE_MATERIALITY")
            elif performance_materiality is not None and gross >= performance_materiality:
                rule_ids.append("ABOVE_PERFORMANCE_MATERIALITY")

        score = sum(WEIGHT[rule] for rule in rule_ids)
        if score < 2:
            continue
        risk = "HIGH" if score >= 4 else "MEDIUM"

        headline_rules = sorted(rule_ids, key=lambda rule: WEIGHT[rule], reverse=True)[:2]
        headline = " and ".join(RULE_LABELS[rule] for rule in headline_rules)
        user_label = ", ".join(users) if users else "unknown user"
        subject_label = user_label
        if len(customer_ids) == 1:
            subject_label = f"{user_label}; customer {customer_ids[0]}"
        title = f"JET exception {journal_key}: {headline} ({subject_label})"

        entity_type = "customer" if len(customer_ids) == 1 else "journal"
        entity_id = customer_ids[0] if len(customer_ids) == 1 else str(journal_key)

        calculated_values = {
            "journal": journal_key,
            "entry_numbers": entry_numbers,
            "users": users,
            "customer_ids": customer_ids,
            "line_count": line_count,
            "gross_debit_eur": float(gross),
            "total_eur": float(gross),
            "booking_date": str(last_booking) if last_booking else None,
            "entry_date": str(entry_date) if entry_date else None,
            "entry_time": str(first_time) if first_time else None,
            "entry_text": top_entry_text or None,
            "jet_score": score,
            "de_minimis_eur": float(de_minimis),
            "materiality_eur": float(materiality) if materiality is not None else None,
            "lock_date": str(lock_date) if lock_date else None,
        }

        candidate_id = str(uuid5(NAMESPACE_URL, f"{dossier_id}:{DETECTOR_NAME}:{journal_key}"))
        connection.execute(
            """
            INSERT INTO candidates (
                candidate_id, dossier_id, detector, title, status, risk,
                entity_type, entity_id, event_date, rule_ids_json,
                evidence_ids_json, calculated_values_json
            ) VALUES (?, ?, ?, ?, 'NEW', ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                candidate_id,
                dossier_id,
                DETECTOR_NAME,
                title,
                risk,
                entity_type,
                entity_id,
                last_booking,
                json.dumps(rule_ids),
                json.dumps(list(dict.fromkeys(evidence_ids))),
                json.dumps(calculated_values),
            ],
        )
        created += 1

    return created
