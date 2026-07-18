export type AuditSummary = {
  dossier_loaded: boolean;
  dossier_id: string | null;
  document_count: number;
  payment_count: number;
  candidate_count: number;
  high_risk_count: number;
  detectors_run: string[];
};

export type Candidate = {
  candidate_id: string;
  dossier_id: string;
  detector: string;
  title: string;
  status: "NEW" | "INVESTIGATING" | "PROMOTED" | "REJECTED" | "MONITORING" | "CLEARED";
  risk: "LOW" | "MEDIUM" | "HIGH";
  entity_type: string;
  entity_id: string;
  event_date: string | null;
  rule_ids: string[];
  evidence_ids: string[];
  calculated_values: Record<string, string | number | null>;
  created_at: string;
};

export type Evidence = {
  source_id: string;
  dossier_id: string;
  source_file: string;
  source_type: string;
  page: number | null;
  sheet: string | null;
  cell: string | null;
  row_number: number | null;
  line_number: number | null;
  paragraph_number: number | null;
  passage: string;
  file_hash: string;
};

export type DocumentPreviewLine = {
  label: string;
  content: string;
  highlighted: boolean;
};

export type DocumentPreview = {
  source_id: string;
  source_file: string;
  source_type: Evidence["source_type"];
  lines: DocumentPreviewLine[];
  truncated: boolean;
};

export type Payment = {
  payment_id: string;
  vendor_id: string;
  vendor_name: string | null;
  payment_date: string;
  amount_eur: string;
  reference: string | null;
  document_number: string | null;
  user_id: string | null;
  source_id: string;
};

export type CandidateDetail = Candidate & {
  evidence: Evidence[];
  payments: Payment[];
};

export type BootstrapResult = {
  dossier_id: string;
  documents_loaded: number;
  vendors_loaded: number;
  payments_loaded: number;
  candidates_created: number;
  approval_threshold_eur: string | null;
  cached: boolean;
};

export type JobEvent = {
  stage: string;
  message: string;
  timestamp: string;
  metrics?: Record<string, number>;
  agent?: string;
  tool?: string;
  summary?: string;
};

export type ProcessingJob<T> = {
  job_id: string;
  kind: "ingestion" | "investigation";
  candidate_id?: string;
  status: "queued" | "running" | "completed" | "failed";
  current_stage: string;
  progress: number;
  message: string;
  metrics?: Record<string, number>;
  events: JobEvent[];
  result: T | null;
  error: string | null;
  started_at: string;
  updated_at: string;
};

export type UploadProgress = {
  loaded: number;
  total: number;
  percent: number;
};

export type Finding = {
  finding_id: string;
  candidate_id: string;
  title: string;
  status: "INDICATION" | "CORROBORATED" | "PROVEN" | "REJECTED";
  risk: "LOW" | "MEDIUM" | "HIGH";
  explanation: string;
  net_effect_eur: string | null;
  vat_effect_eur: string | null;
  cash_effect_eur: string | null;
  evidence_ids: string[];
  counter_evidence_ids: string[];
  missing_evidence: string[];
  innocent_explanations: string[];
};

export type ChatHistoryMessage = {
  role: "user" | "assistant";
  content: string;
};

export type CaseChatAnswer = {
  answer: string;
  evidence_ids: string[];
  follow_up_questions: string[];
};

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = init?.body instanceof FormData;
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: isFormData
      ? init?.headers
      : { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.detail ?? `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export const api = {
  summary: () => request<AuditSummary>("/api/summary"),
  candidates: () => request<Candidate[]>("/api/candidates"),
  reviewProfiles: () => request<Candidate[]>("/api/review-profiles"),
  candidate: (id: string) => request<CandidateDetail>(`/api/candidates/${id}`),
  evidence: (id: string) => request<Evidence>(`/api/evidence/${encodeURIComponent(id)}`),
  evidencePreview: (id: string) =>
    request<DocumentPreview>(`/api/evidence-preview?source_id=${encodeURIComponent(id)}`),
  sourceDocumentUrl: (id: string, inline = false) =>
    `${API_URL}/api/source-document?source_id=${encodeURIComponent(id)}${inline ? "&inline=true" : ""}`,
  bootstrap: () => request("/api/practice/bootstrap", { method: "POST" }),
  startPracticeJob: () =>
    request<ProcessingJob<BootstrapResult>>("/api/practice/jobs", { method: "POST" }),
  uploadDossier: (files: File[]) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    return request<BootstrapResult>("/api/dossiers", { method: "POST", body: form });
  },
  startUploadJob: (
    files: File[],
    onProgress?: (progress: UploadProgress) => void,
  ) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    return new Promise<ProcessingJob<BootstrapResult>>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${API_URL}/api/dossiers/jobs`);
      xhr.upload.addEventListener("progress", (event) => {
        if (!event.lengthComputable) return;
        onProgress?.({
          loaded: event.loaded,
          total: event.total,
          percent: Math.round((event.loaded / event.total) * 100),
        });
      });
      xhr.addEventListener("load", () => {
        const payload = (() => {
          try { return JSON.parse(xhr.responseText); } catch { return null; }
        })();
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(payload as ProcessingJob<BootstrapResult>);
        } else {
          reject(new Error(payload?.detail ?? `Request failed (${xhr.status})`));
        }
      });
      xhr.addEventListener("error", () => reject(new Error("Upload connection failed")));
      xhr.addEventListener("abort", () => reject(new Error("Upload was cancelled")));
      xhr.send(form);
    });
  },
  job: (id: string) => request<ProcessingJob<BootstrapResult>>(`/api/jobs/${id}`),
  investigate: (id: string) => request<Finding>(`/api/candidates/${id}/investigate`, { method: "POST" }),
  startInvestigation: (id: string) =>
    request<ProcessingJob<Finding>>(`/api/candidates/${id}/investigations`, { method: "POST" }),
  investigation: (id: string) =>
    request<ProcessingJob<Finding>>(`/api/investigations/${id}`),
  chat: (id: string, message: string, history: ChatHistoryMessage[]) =>
    request<CaseChatAnswer>(`/api/candidates/${id}/chat`, {
      method: "POST",
      body: JSON.stringify({ message, history }),
    }),
  findings: () => request<Finding[]>("/api/findings"),
};
