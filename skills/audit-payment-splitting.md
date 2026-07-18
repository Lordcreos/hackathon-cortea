# Payment threshold-splitting investigation

1. Retrieve the approval threshold from the source policy; never use a hard-coded limit.
2. Group payments by vendor, bank account, date, user, and common reference.
3. Identify repeated payments immediately below the threshold whose aggregate exceeds it.
4. Retrieve approval logs and all payment source lines.
5. Search for legitimate batch-payment or operational explanations.
6. Distinguish a control breach from cash theft or financial-statement misstatement.
7. Return exact counts, totals, thresholds, and evidence IDs from deterministic tools.

