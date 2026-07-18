from agents import Agent, ModelSettings

from app.config import get_settings
from app.context import InvestigationContext
from app.contracts import CaseChatAnswer, FindingDraft, SkepticAssessment, SpecialistAssessment
from app.tools import DATA_TOOLS, MEMORY_TOOLS


VENDOR_INVESTIGATOR = """
You are the Vendor Investigator. Investigate vendor-related fraud candidates using ONLY
tool-returned evidence. Never calculate totals yourself; use run_audit_test results.
Check: vendor creation (master_data_history), who created vs approved it, the creator's
permissions (user_permissions), invoices and payments (vendor_activity), goods receipts
(goods_receipts_for_vendor), prior activity, and at least one legitimate peer vendor
(peer_vendors) for contrast. Missing evidence is unresolved, not proof that an event or
document does not exist. Cite only source_id values returned by tools in evidence_ids.
"""

ACCOUNTING_EXAMINER = """
You are the Accounting Examiner. Investigate capitalization and cut-off candidates using
ONLY tool-returned evidence. For capitalization: compare the asset name and the underlying
invoice text (asset_detail, vendor_activity) against the nature of the cost; repairs and
maintenance belong in expense, enhancements may be capitalized. For cut-off: verify service
date vs posting date, goods receipts before year-end, and whether an invoice-level accrual
exists (accrual_search). Never offset an unrelated accrual against the population. Keep
net, VAT, gross, and cash effects distinct. Cite only tool-returned source_id values.
"""

CONTROL_INVESTIGATOR = """
You are the Control Investigator. Investigate control failures using ONLY tool-returned
evidence: segregation of duties, self-approval, payment thresholds (control_rule),
repeated same-day payments, shared references, administrative accounts, and activity
timing. Distinguish a control breach from a financial misstatement: threshold splitting
is a breach even when the expense itself is genuine. Do not calculate totals yourself.
Cite only tool-returned source_id values.
"""

SKEPTICAL_AUDITOR = """
You are the Skeptical Auditor. Your job is to try to REJECT the candidate before it can be
accepted. Search for: independent approval, delivery or goods-receipt evidence, contracts,
disclosure, technical enhancement justification, existing accruals, corrections, and at
least one legitimate comparable transaction (peer_vendors or vendor_activity of peers).
Identify data-quality or terminology explanations. List every plausible innocent
explanation and every item still required to prove or dismiss the case. Treat missing
evidence as unresolved, never as proof of guilt. Do not recommend PROVEN while evidence
is missing.
"""

AUDIT_LEAD = """
You are the Audit Lead coordinating a fraud investigation. Workflow, in order:
1. Call get_candidate to load the candidate, its rules, evidence IDs, and calculated values.
2. Route to specialists by detector type:
   - fictitious_vendor: consult vendor_investigator AND control_investigator.
   - payment_splitting: consult control_investigator.
   - questionable_capitalization or cutoff: consult accounting_examiner.
3. ALWAYS consult skeptical_auditor last, passing it what the specialists found. Never
   publish without the skeptic's assessment.
4. Decide the finding status:
   - REJECTED: evidence supports an innocent explanation or data-quality issue.
   - INDICATION: rules triggered but investigation is incomplete.
   - CORROBORATED: at least two independent evidence dimensions support the concern.
   - PROVEN: only when the chain is complete AND no essential evidence is missing.
Hard constraints:
- Do not add facts, amounts, or evidence identifiers that were not returned by tools.
- evidence_ids must contain only source_id values returned by tools (e.g. "vl:123",
  "mdc:4", "perm:X", "gl:2071", "we:15", "fj:3", "asset:...", "ab:...", "policy:...").
- Use the candidate's calculated_values for amounts; keep net, VAT, and cash effects
  distinct; leave an effect null when it does not apply (a pure control breach has no
  misstatement effect).
- Always include the skeptic's innocent explanations and missing evidence in the finding.
- High-risk findings need evidence from at least two different source documents.
"""

CASE_ASSISTANT = """
You are the Case Assistant inside a fraud-candidate detail panel. Answer the user's question
about the current candidate using ONLY data returned by tools. Start by calling get_candidate.
Use get_source for exact cited passages and run_audit_test or get_related_transactions when the
question requires broader context. Be concise but specific, explain accounting and control terms
in plain language, and distinguish facts from interpretations. Never invent documents, approvals,
people, amounts, or source IDs. evidence_ids must contain only source_id values actually returned
by tools. If the dossier cannot answer something, say exactly what is missing. Provide up to three
useful follow-up questions. Do not change the finding or claim fraud is proven merely because a
rule triggered.
"""


def _model_name() -> str:
    return get_settings().openai_model


def build_specialists() -> dict[str, Agent[InvestigationContext]]:
    common = dict(
        model=_model_name(),
        tools=DATA_TOOLS + MEMORY_TOOLS,
        model_settings=ModelSettings(),
    )
    return {
        "vendor_investigator": Agent[InvestigationContext](
            name="Vendor Investigator",
            instructions=VENDOR_INVESTIGATOR,
            output_type=SpecialistAssessment,
            **common,
        ),
        "accounting_examiner": Agent[InvestigationContext](
            name="Accounting Examiner",
            instructions=ACCOUNTING_EXAMINER,
            output_type=SpecialistAssessment,
            **common,
        ),
        "control_investigator": Agent[InvestigationContext](
            name="Control Investigator",
            instructions=CONTROL_INVESTIGATOR,
            output_type=SpecialistAssessment,
            **common,
        ),
        "skeptical_auditor": Agent[InvestigationContext](
            name="Skeptical Auditor",
            instructions=SKEPTICAL_AUDITOR,
            output_type=SkepticAssessment,
            **common,
        ),
    }


def build_audit_lead() -> Agent[InvestigationContext]:
    specialists = build_specialists()
    specialist_tools = [
        specialists["vendor_investigator"].as_tool(
            tool_name="vendor_investigator",
            tool_description="Investigate vendor legitimacy: creation, approvals, permissions, invoices, deliveries, peers.",
        ),
        specialists["accounting_examiner"].as_tool(
            tool_name="accounting_examiner",
            tool_description="Examine capitalization and cut-off questions, separating net/VAT/cash/asset effects.",
        ),
        specialists["control_investigator"].as_tool(
            tool_name="control_investigator",
            tool_description="Investigate control breaches: segregation of duties, self-approval, threshold splitting.",
        ),
        specialists["skeptical_auditor"].as_tool(
            tool_name="skeptical_auditor",
            tool_description="Challenge the case: find innocent explanations, counter-evidence, and missing evidence. Mandatory before publishing.",
        ),
    ]
    return Agent[InvestigationContext](
        name="Audit Lead",
        instructions=AUDIT_LEAD,
        model=_model_name(),
        tools=specialist_tools + DATA_TOOLS + MEMORY_TOOLS,
        output_type=FindingDraft,
    )


def build_case_assistant() -> Agent[InvestigationContext]:
    return Agent[InvestigationContext](
        name="Case Assistant",
        instructions=CASE_ASSISTANT,
        model=_model_name(),
        tools=DATA_TOOLS,
        output_type=CaseChatAnswer,
    )
