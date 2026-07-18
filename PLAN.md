# Cortea Fraud Auditor - Detailed Delivery Plan

## 1. Objective

Build an interactive audit-agent system that can analyze a previously unseen dossier, identify fraud patterns without relying on known names or IDs, challenge its own findings, and attach every numerical or factual claim to an exact document location.

The system must optimize both recall and precision:

- Detect layered fraud across multiple documents.
- Avoid accusing legitimate decoys.
- Distinguish anomaly, corroborated indication, and proven fraud.
- Reproduce every calculation deterministically.
- Preserve original German and English passages.

## 2. Architecture

```text
Next.js auditor workspace
        |
        | HTTP + Server-Sent Events
        v
FastAPI orchestration service
        |
        +-- Ingestion and provenance
        +-- DuckDB audit tests
        +-- OpenAI specialist agents
        +-- Evidence guardrails
        +-- Cognee Cloud memory
        |
        v
Source dossier + audit.duckdb
```

### Responsibility boundaries

| Component | Responsibility | Must not do |
|---|---|---|
| DuckDB | Totals, matching, grouping, thresholds, reproducible rules | Decide whether fraud is proven |
| Cognee | Entity relationships, evidence retrieval, counter-evidence, durable investigation memory | Be the authoritative calculator |
| OpenAI agents | Investigate candidates, interpret passages, challenge conclusions, explain findings | Invent facts, totals, or sources |
| FastAPI | Orchestration, validation, file access, job status, API contracts | Expose provider keys to the browser |
| Next.js | Investigation UX, timelines, evidence navigation, agent trace | Perform accounting calculations |

## 3. Dataset strategy

### Source dataset

Cognee dataset: `cortea-fraud-practice`

- Stores the original dossier.
- Used for source inventory and backup.
- Not cognified in full because row-level ledgers are expensive and poor semantic-memory inputs.

### Investigation brain

Cognee dataset: `cortea-fraud-investigation-brain`

- Stores compact evidence packs created from candidates.
- Stores facts, relationships, counter-evidence, and missing evidence.
- Used by investigator agents through scoped recall.

### Evaluation data

Practice ground truth is stored only under `evals/` and is never supplied to investigator prompts. Known findings and clean decoys measure performance but must not become agent memory.

## 4. Core contracts

### Evidence

Every extracted fact receives a stable evidence identifier and exact coordinates:

```json
{
  "id": "gl:20207",
  "document_id": "sha256:...",
  "source_file": "Sachkonten/Sachkontobuchungen.txt",
  "source_type": "txt",
  "page": null,
  "sheet": null,
  "cell": null,
  "row": null,
  "line": 20207,
  "passage": "...",
  "file_hash": "..."
}
```

### Candidate

A deterministic detector emits a candidate, not a fraud verdict:

```json
{
  "id": "candidate:...",
  "detector": "payment_splitting",
  "entity_ids": ["vendor:200007"],
  "rule_ids": ["SAME_DAY", "BELOW_THRESHOLD", "AGGREGATE_ABOVE_THRESHOLD"],
  "evidence_ids": ["gl:20207", "gl:20209"],
  "calculated_values": {
    "payment_count": 4,
    "total_eur": 39040,
    "approval_threshold_eur": 10000
  }
}
```

### Finding

Agents transform a candidate into a validated finding:

```json
{
  "id": "finding:...",
  "status": "CORROBORATED",
  "risk": "HIGH",
  "net_effect_eur": null,
  "cash_effect_eur": 39040,
  "evidence_ids": [],
  "counter_evidence_ids": [],
  "missing_evidence": [],
  "innocent_explanations": []
}
```

Allowed statuses:

- `INDICATION`: one or more rules triggered; investigation incomplete.
- `CORROBORATED`: independent evidence dimensions support the concern.
- `PROVEN`: the chain is complete and material counter-explanations are resolved.
- `REJECTED`: evidence supports an innocent explanation or data-quality issue.

## 5. Ingestion roadmap

### Phase 1 - structured sources

- General-ledger TXT.
- Vendor and customer subledgers.
- CSV supporting schedules.
- Excel open-item, permission, and balance schedules.
- Normalize German dates and decimal commas.
- Store money as `DECIMAL(18,2)`.
- Preserve identifiers as strings.

### Phase 2 - narrative sources

- DOCX paragraph extraction.
- PDF text blocks with page and bounding box.
- OCR fallback for scanned documents.
- Original-passage preservation.
- Multilingual accounting-term mapping.

### Quality controls

- File SHA-256 inventory.
- Row counts before and after ingestion.
- Debit/credit balance checks.
- Duplicate document detection.
- Invalid date/amount quarantine.
- Source-coordinate existence checks.

## 6. Detector roadmap

### D1 - payment splitting

Generic inputs:

- Approval threshold extracted from policy.
- Payment population.
- Vendor, date, reference, user, and amount.

Rules:

- Same vendor and date.
- Two or more payments.
- Each payment between 90% and 100% of the limit.
- Aggregate amount reaches or exceeds the limit.
- Common reference increases confidence.

Acceptance:

- Detect the seeded split-payment case.
- Do not contain the seeded vendor/date/amounts in code.
- Provide the policy source and every payment source.

### D2 - new vendor / fictitious services

Rules:

- Vendor created during the period.
- Creator equals approver.
- User holds incompatible permissions.
- First invoice/payment soon after creation.
- Recurring round or vague service invoices.
- No prior activity.
- Missing contract/deliverables in the dossier.
- Delivery evidence and independent approval reduce risk.

Acceptance:

- Detect the suspicious service vendor.
- Reject the legitimate new-material vendor.
- Distinguish net expense, VAT, and gross cash paid.

### D3 - questionable capitalization

Rules:

- Repair/maintenance vocabulary.
- Debit to fixed-asset account.
- Matching asset-register addition.
- Missing investment authorization.
- Technical enhancement evidence reduces risk.

Acceptance:

- Detect the repair-type additions.
- Reject the documented production-line investment.

### D4 - cut-off

Rules:

- Service or goods receipt before year-end.
- Invoice/posting after year-end.
- No invoice-level matching accrual or liability.
- Inventory accounting handled separately from expenses.

Acceptance:

- Match invoices individually.
- Do not offset an unrelated accrual against the population.
- Report only the unreconciled amount.

## 7. Agent ecosystem

### Vendor Investigator

- Receives only vendor-related candidates.
- Retrieves vendor creation, approvals, permissions, invoices, payments, deliveries, and contracts.
- Compares against a legitimate peer.
- Produces a structured specialist assessment.

### Accounting Examiner

- Investigates capitalization and cut-off.
- Separates net, VAT, gross, cash, asset, and profit effects.
- Retrieves policy and technical support.

### Control Investigator

- Investigates segregation of duties, self-approval, threshold splitting, admin use, and after-hours activity.
- Does not calculate totals itself.

### Skeptical Auditor

- Attempts to reject every candidate.
- Searches for independent approval, delivery, contract, disclosure, correction, or legitimate peer evidence.
- Treats missing evidence as unresolved, never as proof of non-existence.

### Audit Lead

- Uses specialists as tools under explicit orchestration.
- Merges compatible conclusions.
- Sends the draft through deterministic evidence guardrails.
- Publishes or rejects the final finding.

## 8. Agent tools

Only narrow, auditable tools are exposed:

- `run_audit_test(test_name, parameters)` - prepared SQL only.
- `get_candidate(candidate_id)`.
- `get_source(source_id)`.
- `get_related_transactions(entity_id)`.
- `recall_evidence(query, mode, dataset_id, context_only)`.
- `remember_evidence_pack(candidate_id)`.

No arbitrary shell, unrestricted SQL, unrestricted web search, or direct filesystem access is exposed to audit agents.

## 9. Guardrails

### Numerical guard

- Every amount must reference evidence and a reproducible calculation.
- Net, VAT, gross, cash effect, and financial-statement effect are distinct fields.

### Citation guard

- Every evidence ID must exist.
- Coordinates must resolve to the original source.
- Quoted passages must match the stored passage.

### Corroboration guard

- High-risk findings require at least two independent evidence dimensions.
- `PROVEN` is blocked while essential evidence is missing.

### Counter-evidence guard

- Every published finding must include plausible innocent explanations.
- Every candidate must be processed by the Skeptical Auditor.

## 10. API roadmap

### Implemented in the first vertical slice

- `GET /health`
- `POST /api/practice/bootstrap`
- `GET /api/summary`
- `GET /api/candidates`
- `GET /api/candidates/{id}`
- `GET /api/evidence/{source_id}`

### Next

- `POST /api/dossiers`
- `POST /api/dossiers/{id}/analyze`
- `GET /api/jobs/{id}`
- `GET /api/jobs/{id}/events`
- `GET /api/findings`
- `GET /api/findings/{id}`
- `POST /api/findings/{id}/investigate`
- `POST /api/findings/{id}/challenge`
- `POST /api/evaluations/run`

## 11. Frontend roadmap

### Investigation board

- Dossier status.
- Candidate and finding counts.
- Total exposure by effect type.
- Filter by risk, status, detector, entity, and period.

### Case detail

- Event timeline.
- Entity relationship graph.
- Triggered rules.
- Specialist assessments.
- Skeptic objections.
- Missing evidence.
- Evidence drawer.

### Document viewer

- PDF page navigation and highlight.
- Excel sheet/cell view.
- CSV/TXT row or line view.
- Original and normalized values side by side.

### Agent trace

- Tool calls.
- Retrieved evidence IDs.
- Specialist outputs.
- Guardrail results.
- Final decision.

## 12. Evaluation

### Metrics

- Finding recall.
- False-positive rate.
- Citation accuracy.
- Amount accuracy.
- Status accuracy.
- Evidence coverage.
- Agent/tool latency and cost.

### Practice acceptance gate

- All seeded fraud patterns found.
- All documented decoys rejected.
- No hard-coded answer identifiers in detectors or prompts.
- Every number has at least one valid source.
- Every high-risk case uses multiple sources.
- Dossier can be replaced without code changes.

## 13. Delivery sequence

### Milestone 1 - vertical slice

- Monorepo and Docker Compose.
- FastAPI health and schema initialization.
- Practice-ledger ingestion.
- Payment-threshold extraction.
- Split-payment detector.
- Next.js candidate dashboard.

### Milestone 2 - evidence viewer

- Source inventory.
- Evidence API.
- TXT/CSV line viewer.
- PDF.js viewer.
- Excel cell viewer.

### Milestone 3 - remaining detectors

- New vendor.
- Capitalization.
- Cut-off.
- Detector unit tests.

### Milestone 4 - Cognee memory

- Evidence-pack generation.
- Scoped remember/recall.
- Fraud-specific Cognee skills.
- Context-only retrieval tests.

### Milestone 5 - agents

- Specialist structured outputs.
- Manager-style Audit Lead.
- Skeptic pass.
- Evidence guardrails.
- OpenAI trace inspection.

### Milestone 6 - demo hardening

- Evaluation dashboard.
- Final-dossier reset/import flow.
- Loading and error states.
- Two-minute deterministic demo path.
- Public README and architecture diagram.

## 14. Non-goals for the hackathon

- Production authentication and multi-tenancy.
- Redis, Celery, Kafka, Neo4j, or an additional vector database.
- Training or fine-tuning a model.
- Fully autonomous agents with unrestricted tools.
- Perfect parsing of every possible accounting export.
- Replacing auditor judgment.

## 15. Definition of done

The project is demo-ready when an auditor can:

1. Load an unseen dossier.
2. Run deterministic audit tests.
3. Open a prioritized candidate.
4. Observe specialist and skeptic assessments.
5. Reproduce every amount.
6. Open every source at the exact location.
7. See why a candidate was published or rejected.

