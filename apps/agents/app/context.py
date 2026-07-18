from dataclasses import dataclass

from app.client import AuditDataClient
from app.config import Settings


@dataclass
class InvestigationContext:
    dossier_id: str
    data_client: AuditDataClient
    settings: Settings
