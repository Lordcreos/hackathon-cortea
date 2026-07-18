from typing import Literal

from pydantic import BaseModel, Field


FindingStatus = Literal["INDICATION", "CORROBORATED", "PROVEN", "REJECTED"]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH"]


class SpecialistAssessment(BaseModel):
    candidate_id: str
    conclusion: str
    evidence_ids: list[str]
    counter_evidence_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    innocent_explanations: list[str] = Field(default_factory=list)


class SkepticAssessment(BaseModel):
    candidate_id: str
    recommended_status: FindingStatus
    innocent_explanations: list[str]
    missing_evidence: list[str] = Field(default_factory=list)
    counter_evidence_ids: list[str] = Field(default_factory=list)
    reasoning: str


class FindingDraft(BaseModel):
    candidate_id: str
    title: str
    status: FindingStatus
    risk: RiskLevel
    explanation: str
    net_effect_eur: float | None = None
    vat_effect_eur: float | None = None
    cash_effect_eur: float | None = None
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
    net_effect_eur: float | None = None
    vat_effect_eur: float | None = None
    cash_effect_eur: float | None = None
    evidence_ids: list[str]
    counter_evidence_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    innocent_explanations: list[str] = Field(default_factory=list)
