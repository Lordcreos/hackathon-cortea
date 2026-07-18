from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field


SourceType = Literal["pdf", "xlsx", "csv", "txt", "docx", "xml"]
CandidateStatus = Literal[
    "NEW",
    "INVESTIGATING",
    "PROMOTED",
    "REJECTED",
    "MONITORING",
    "CLEARED",
]
FindingStatus = Literal["INDICATION", "CORROBORATED", "PROVEN", "REJECTED"]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH"]


class Evidence(BaseModel):
    source_id: str
    dossier_id: str
    source_file: str
    source_type: SourceType
    page: int | None = None
    sheet: str | None = None
    cell: str | None = None
    row_number: int | None = None
    line_number: int | None = None
    paragraph_number: int | None = None
    passage: str
    file_hash: str


class DocumentPreviewLine(BaseModel):
    label: str
    content: str
    highlighted: bool = False


class DocumentPreview(BaseModel):
    source_id: str
    source_file: str
    source_type: SourceType
    lines: list[DocumentPreviewLine] = Field(default_factory=list)
    truncated: bool = False


class PaymentItem(BaseModel):
    payment_id: str
    vendor_id: str
    vendor_name: str | None = None
    payment_date: date
    amount_eur: Decimal
    reference: str | None = None
    document_number: str | None = None
    user_id: str | None = None
    source_id: str


class Candidate(BaseModel):
    candidate_id: str
    dossier_id: str
    detector: str
    title: str
    status: CandidateStatus
    risk: RiskLevel
    entity_type: str
    entity_id: str
    event_date: date | None = None
    rule_ids: list[str]
    evidence_ids: list[str]
    calculated_values: dict[str, Any]
    created_at: datetime


class CandidateDetail(Candidate):
    evidence: list[Evidence] = Field(default_factory=list)
    payments: list[PaymentItem] = Field(default_factory=list)


class AuditSummary(BaseModel):
    dossier_loaded: bool
    dossier_id: str | None = None
    document_count: int = 0
    payment_count: int = 0
    candidate_count: int = 0
    high_risk_count: int = 0
    detectors_run: list[str] = Field(default_factory=list)


class BootstrapResult(BaseModel):
    dossier_id: str
    documents_loaded: int
    vendors_loaded: int
    payments_loaded: int
    candidates_created: int
    approval_threshold_eur: Decimal | None = None
    cached: bool = False


class SpecialistAssessment(BaseModel):
    candidate_id: str
    conclusion: str
    evidence_ids: list[str]
    counter_evidence_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    innocent_explanations: list[str] = Field(default_factory=list)


class FindingDraft(BaseModel):
    candidate_id: str
    title: str
    status: FindingStatus
    risk: RiskLevel
    explanation: str
    net_effect_eur: Decimal | None = None
    vat_effect_eur: Decimal | None = None
    cash_effect_eur: Decimal | None = None
    evidence_ids: list[str]
    counter_evidence_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    innocent_explanations: list[str] = Field(default_factory=list)


class Finding(BaseModel):
    finding_id: str
    candidate_id: str
    title: str
    status: FindingStatus
    risk: RiskLevel
    explanation: str
    net_effect_eur: Decimal | None = None
    vat_effect_eur: Decimal | None = None
    cash_effect_eur: Decimal | None = None
    evidence_ids: list[str]
    counter_evidence_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    innocent_explanations: list[str] = Field(default_factory=list)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class CaseChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)


class CaseChatAnswer(BaseModel):
    answer: str
    evidence_ids: list[str] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)
