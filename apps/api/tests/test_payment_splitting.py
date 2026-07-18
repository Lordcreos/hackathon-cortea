from decimal import Decimal

import duckdb

from app.database import SCHEMA_SQL
from app.detectors.payment_splitting import detect_payment_splitting


def test_detects_generic_split_payments_without_seeded_ids():
    connection = duckdb.connect(":memory:")
    connection.execute(SCHEMA_SQL)
    connection.execute(
        """
        INSERT INTO control_rules VALUES (
            'control-1', 'test', 'PAYMENT_SECOND_APPROVAL', 10000,
            'Second approval from EUR 10,000', 'policy:test'
        )
        """
    )
    connection.execute(
        """
        INSERT INTO vendors VALUES
          ('test', 'V-42', 'Example Vendor', NULL, 'vendor:V-42')
        """
    )
    for index, amount in enumerate((Decimal("9700"), Decimal("9800"), Decimal("9900"))):
        source_id = f"test:{index}"
        connection.execute(
            """
            INSERT INTO payments VALUES (
                ?, 'test', 'V-42', DATE '2025-10-14', ?, 'EUR',
                'BATCH-42', ?, 'U-1', TIME '09:00:00', ?
            )
            """,
            [source_id, amount, f"PAY-{index}", source_id],
        )

    assert detect_payment_splitting(connection, "test") == 1
    candidate = connection.execute(
        "SELECT entity_id, risk, calculated_values_json FROM candidates"
    ).fetchone()
    assert candidate[0] == "V-42"
    assert candidate[1] == "HIGH"
    assert '"total_eur": 29400.0' in candidate[2]

