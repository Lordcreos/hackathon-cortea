from app.contracts import Evidence, Finding


class EvidenceGuardError(ValueError):
    pass


def validate_finding(finding: Finding, evidence: dict[str, Evidence]) -> None:
    referenced_ids = set(finding.evidence_ids)
    amount_fields = (
        finding.net_effect_eur,
        finding.vat_effect_eur,
        finding.cash_effect_eur,
    )
    if any(amount is not None for amount in amount_fields) and not referenced_ids:
        raise EvidenceGuardError("No number without a source")

    missing_ids = referenced_ids.difference(evidence)
    if missing_ids:
        raise EvidenceGuardError(f"Unknown evidence IDs: {sorted(missing_ids)}")

    unresolved_coordinates = [
        item.source_id
        for item in (evidence[source_id] for source_id in referenced_ids)
        if not any(
            (
                item.page,
                item.sheet and item.cell,
                item.row_number,
                item.line_number,
                item.paragraph_number,
            )
        )
    ]
    if unresolved_coordinates:
        raise EvidenceGuardError(
            f"Evidence without a resolvable source location: {unresolved_coordinates}"
        )

    if finding.risk == "HIGH":
        source_files = {evidence[source_id].source_file for source_id in referenced_ids}
        if len(source_files) < 2:
            raise EvidenceGuardError("High-risk findings require multiple source documents")

    if finding.status == "PROVEN" and finding.missing_evidence:
        raise EvidenceGuardError("A finding cannot be proven while essential evidence is missing")

    if not finding.innocent_explanations:
        raise EvidenceGuardError("Every finding must record plausible innocent explanations")

