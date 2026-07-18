"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { EvidencePanel } from "@/components/evidence-panel";
import {
  BackendActivityPanel,
  type ClientActivity,
} from "@/components/backend-activity-panel";
import { MetricCard } from "@/components/metric-card";
import { ProcessingFlow } from "@/components/processing-flow";
import {
  api,
  type AuditSummary,
  type BootstrapResult,
  type Candidate,
  type CandidateDetail,
  type Finding,
  type ProcessingJob,
} from "@/lib/api";

const emptySummary: AuditSummary = {
  dossier_loaded: false,
  dossier_id: null,
  document_count: 0,
  payment_count: 0,
  candidate_count: 0,
  high_risk_count: 0,
  detectors_run: [],
};

const eur = new Intl.NumberFormat("en-DE", {
  style: "currency",
  currency: "EUR",
  maximumFractionDigits: 0,
});

type RiskFilter = "ALL" | "SAFE" | Candidate["risk"];
const PROFILE_PAGE_SIZE = 15;

export default function Home() {
  const [summary, setSummary] = useState<AuditSummary>(emptySummary);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [profiles, setProfiles] = useState<Candidate[]>([]);
  const [riskFilter, setRiskFilter] = useState<RiskFilter>("ALL");
  const [profileSearch, setProfileSearch] = useState("");
  const [profilePage, setProfilePage] = useState(1);
  const [selected, setSelected] = useState<CandidateDetail | null>(null);
  const [sessionReady, setSessionReady] = useState(false);
  const [bootstrapping, setBootstrapping] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [finding, setFinding] = useState<Finding | null>(null);
  const [investigating, setInvestigating] = useState(false);
  const [investigateError, setInvestigateError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadSummary, setUploadSummary] = useState<string | null>(null);
  const [ingestionJob, setIngestionJob] = useState<ProcessingJob<BootstrapResult> | null>(null);
  const [investigationJob, setInvestigationJob] = useState<ProcessingJob<Finding> | null>(null);
  const [clientActivity, setClientActivity] = useState<ClientActivity | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const refresh = useCallback(async () => {
    try {
      const [nextSummary, nextCandidates, nextProfiles] = await Promise.all([
        api.summary(),
        api.candidates(),
        api.reviewProfiles(),
      ]);
      setSummary(nextSummary);
      setCandidates(nextCandidates);
      setProfiles(nextProfiles);
      setError(null);
      return true;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not reach the audit API");
      return false;
    }
  }, []);

  async function waitForIngestion(initial: ProcessingJob<BootstrapResult>) {
    let job = initial;
    setIngestionJob(job);
    while (job.status === "queued" || job.status === "running") {
      await new Promise((resolve) => window.setTimeout(resolve, 700));
      job = await api.job(job.job_id);
      setIngestionJob(job);
    }
    if (job.status === "failed" || !job.result) {
      throw new Error(job.error ?? "Dossier processing failed");
    }
    return job.result;
  }

  async function bootstrap() {
    setBootstrapping(true);
    setSessionReady(false);
    setSummary(emptySummary);
    setCandidates([]);
    setProfiles([]);
    setError(null);
    setIngestionJob(null);
    setClientActivity({
      kind: "practice",
      stage: "waiting_for_backend",
      message: "Starting the practice dossier pipeline",
      progress: 2,
      startedAt: new Date().toISOString(),
    });
    try {
      const initial = await api.startPracticeJob();
      setClientActivity(null);
      const result = await waitForIngestion(initial);
      setUploadSummary(
        `${result.cached ? "Reused" : "Prepared"} ${result.documents_loaded} documents · ${result.candidates_created} candidates`,
      );
      setSessionReady(await refresh());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Dossier ingestion failed");
      setClientActivity(null);
    } finally {
      setBootstrapping(false);
    }
  }

  async function openCandidate(candidateId: string) {
    try {
      setFinding(null);
      setInvestigationJob(null);
      setInvestigateError(null);
      const [detail, findings] = await Promise.all([api.candidate(candidateId), api.findings()]);
      setSelected(detail);
      setFinding(findings.find((item) => item.candidate_id === candidateId) ?? null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not load candidate evidence");
    }
  }

  async function uploadDocuments(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);
    setUploading(true);
    setSessionReady(false);
    setSummary(emptySummary);
    setCandidates([]);
    setError(null);
    setUploadSummary(null);
    setProfiles([]);
    setSelected(null);
    setFinding(null);
    setIngestionJob(null);
    setInvestigationJob(null);
    setClientActivity({
      kind: "upload",
      stage: "preparing_upload",
      message: "Preparing documents for upload",
      progress: 1,
      startedAt: new Date().toISOString(),
      files: files.length,
      loaded: 0,
      total: files.reduce((sum, file) => sum + file.size, 0),
      transferPercent: 0,
    });
    try {
      const initial = await api.startUploadJob(files, ({ loaded, total, percent }) => {
        setClientActivity((current) => ({
          kind: "upload",
          stage: percent === 100 ? "waiting_for_backend" : "transferring_files",
          message: percent === 100
            ? "Upload complete; waiting for backend job"
            : `Uploading ${files.length} document(s)`,
          progress: Math.max(1, Math.round(percent * 0.06)),
          startedAt: current?.startedAt ?? new Date().toISOString(),
          files: files.length,
          loaded,
          total,
          transferPercent: percent,
        }));
      });
      setClientActivity(null);
      const result = await waitForIngestion(initial);
      setUploadSummary(
        `${result.cached ? "Reused unchanged dossier" : "New dossier analyzed"} · ${result.documents_loaded} documents · ${result.candidates_created} fraud candidates`,
      );
      setSessionReady(await refresh());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Document upload failed");
      setClientActivity(null);
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function investigate(candidateId: string) {
    setInvestigating(true);
    setInvestigateError(null);
    setInvestigationJob(null);
    setClientActivity({
      kind: "investigation",
      stage: "candidate_context",
      message: "Sending the candidate to the agent service",
      progress: 3,
      startedAt: new Date().toISOString(),
    });
    try {
      let job = await api.startInvestigation(candidateId);
      setClientActivity(null);
      setInvestigationJob(job);
      while (job.status === "queued" || job.status === "running") {
        await new Promise((resolve) => window.setTimeout(resolve, 900));
        job = await api.investigation(job.job_id);
        setInvestigationJob(job);
      }
      if (job.status === "failed" || !job.result) {
        throw new Error(job.error ?? "Agent investigation failed");
      }
      setFinding(job.result);
      await refresh();
    } catch (reason) {
      setClientActivity(null);
      setInvestigateError(
        reason instanceof Error ? reason.message : "Agent investigation failed",
      );
    } finally {
      setInvestigating(false);
    }
  }

  const totalExposure = candidates.reduce(
    (total, candidate) => total + Number(candidate.calculated_values.total_eur ?? 0),
    0,
  );
  const profileCounts = useMemo(() => ({
    ALL: profiles.length,
    HIGH: profiles.filter((profile) => profile.risk === "HIGH").length,
    MEDIUM: profiles.filter((profile) => profile.risk === "MEDIUM").length,
    LOW: profiles.filter((profile) => profile.risk === "LOW").length,
    SAFE: profiles.filter((profile) => profile.risk !== "HIGH").length,
  }), [profiles]);
  const filteredProfiles = useMemo(() => {
    const query = profileSearch.trim().toLocaleLowerCase();
    return profiles.filter((profile) => {
      const matchesRisk = riskFilter === "ALL"
        || (riskFilter === "SAFE" && profile.risk !== "HIGH")
        || profile.risk === riskFilter;
      if (!matchesRisk) return false;
      if (!query) return true;
      return [
        profile.title,
        profile.entity_id,
        profile.entity_type,
        profile.detector,
        profile.risk,
        profile.status,
      ].some((value) => value.toLocaleLowerCase().includes(query));
    });
  }, [profileSearch, profiles, riskFilter]);
  const profilePageCount = Math.max(1, Math.ceil(filteredProfiles.length / PROFILE_PAGE_SIZE));
  const paginatedProfiles = useMemo(() => {
    const start = (profilePage - 1) * PROFILE_PAGE_SIZE;
    return filteredProfiles.slice(start, start + PROFILE_PAGE_SIZE);
  }, [filteredProfiles, profilePage]);
  const visibleProfilePages = useMemo(() => {
    const length = Math.min(5, profilePageCount);
    const start = Math.max(1, Math.min(profilePage - 2, profilePageCount - length + 1));
    return Array.from({ length }, (_, index) => start + index);
  }, [profilePage, profilePageCount]);
  const firstVisibleProfile = filteredProfiles.length
    ? (profilePage - 1) * PROFILE_PAGE_SIZE + 1
    : 0;
  const lastVisibleProfile = Math.min(
    profilePage * PROFILE_PAGE_SIZE,
    filteredProfiles.length,
  );

  useEffect(() => {
    setProfilePage(1);
  }, [profileSearch, riskFilter]);

  useEffect(() => {
    setProfilePage((current) => Math.min(current, profilePageCount));
  }, [profilePageCount]);
  const backendBusy = uploading || bootstrapping || investigating;

  return (
    <main>
      <header className="topbar">
        <a className="brand" href="#">
          <span className="brand__mark">C</span>
          <span>Cortea</span>
          <em>Fraud Auditor</em>
        </a>
        <nav className="topnav" aria-label="Primary navigation">
          <a className="active" href="#investigations">Investigations</a>
          <a href="#agents">Agents</a>
          <a href="#documents">Documents</a>
          <a href="#evaluation">Evaluation</a>
        </nav>
        <div className={`system-status${error ? " system-status--error" : backendBusy ? " system-status--busy" : ""}`}>
          <span /> {error ? "Backend issue" : backendBusy ? "Backend processing" : "Systems ready"}
        </div>
      </header>

      <section className="hero">
        <div>
          <div className="eyebrow">Evidence-first audit workspace</div>
          <h1>Follow the money.<br /><span>Prove every claim.</span></h1>
          <p>
            Deterministic audit tests surface anomalies. Specialist agents investigate them.
            Every number resolves to the original document.
          </p>
        </div>
        <div className="hero-actions">
          <input
            ref={fileInput}
            type="file"
            multiple
            hidden
            accept=".zip,.txt,.csv,.xlsx,.docx,.pdf,.xml,.dtd"
            onChange={(event) => void uploadDocuments(event.target.files)}
          />
          <button
            className="primary-button"
            onClick={() => fileInput.current?.click()}
            disabled={uploading || bootstrapping}
          >
            {uploading ? <span className="spinner" /> : <span className="button-icon">⬆</span>}
            {uploading ? "Analyzing documents…" : "Upload dossier documents"}
          </button>
          <button
            className="ghost-button"
            onClick={bootstrap}
            disabled={uploading || bootstrapping}
          >
            {bootstrapping ? "Loading…" : "Use practice dossier"}
          </button>
          {uploadSummary && <div className="upload-summary">{uploadSummary}</div>}
        </div>
      </section>

      {ingestionJob && <ProcessingFlow job={ingestionJob} />}

      {error && <div className="error-banner"><strong>API error</strong><span>{error}</span></div>}

      {sessionReady && (
        <>
          <section className="metrics" aria-label="Audit metrics">
            <MetricCard label="Source documents" value={summary.document_count} detail="Inventory with SHA-256" />
            <MetricCard label="Payments tested" value={summary.payment_count} detail="Creditor payment population" />
            <MetricCard label="Candidates" value={summary.candidate_count} detail="Require agent investigation" tone="risk" />
            <MetricCard label="Exposure" value={eur.format(totalExposure)} detail="Candidate cash movements" tone="risk" />
          </section>

          <section className="workspace" id="investigations">
        <div className="section-heading">
          <div>
            <div className="eyebrow">Risk and control profiles</div>
            <h2>Audit profiles</h2>
          </div>
          <div className="detector-status">
            <span>{summary.detectors_run.length || 0}</span> detectors reporting
          </div>
        </div>

        <div className="profile-filters" aria-label="Filter audit profiles by risk">
          {([
            ["ALL", "All profiles"],
            ["HIGH", "High risk"],
            ["MEDIUM", "Medium"],
            ["LOW", "Low"],
            ["SAFE", "Safe · Low + Medium"],
          ] as const).map(([value, label]) => (
            <button
              aria-pressed={riskFilter === value}
              className={`profile-filter profile-filter--${value.toLowerCase()}${riskFilter === value ? " profile-filter--active" : ""}`}
              key={value}
              onClick={() => setRiskFilter(value)}
              type="button"
            >
              <span>{label}</span>
              <strong>{profileCounts[value]}</strong>
            </button>
          ))}
        </div>

        <div className="profile-tools">
          <label className="profile-search">
            <span>Search profiles</span>
            <div>
              <span aria-hidden="true">⌕</span>
              <input
                aria-label="Search audit profiles"
                onChange={(event) => setProfileSearch(event.target.value)}
                placeholder="Vendor, entity, detector, status…"
                type="search"
                value={profileSearch}
              />
              {profileSearch && (
                <button
                  aria-label="Clear profile search"
                  onClick={() => setProfileSearch("")}
                  type="button"
                >
                  ×
                </button>
              )}
            </div>
          </label>
          <div className="profile-results" aria-live="polite">
            <strong>{filteredProfiles.length}</strong>
            <span>matching profiles</span>
            <small>Showing {firstVisibleProfile}–{lastVisibleProfile}</small>
          </div>
        </div>

        <div className="candidate-table">
          <div className="candidate-table__head">
            <span>Risk</span><span>Case</span><span>Entity</span><span>Date</span><span>Exposure</span><span>Evidence</span><span />
          </div>
          {!summary.dossier_loaded && (
            <div className="empty-state">
              <div className="empty-state__icon">⌁</div>
              <h3>No dossier loaded</h3>
              <p>Load the practice dossier to normalize transactions and run the first audit test.</p>
            </div>
          )}
          {summary.dossier_loaded && filteredProfiles.length === 0 && (
            <div className="empty-state empty-state--filter">
              <div className="empty-state__icon">✓</div>
              <h3>No matching profiles</h3>
              <p>Try another risk filter or clear the search term.</p>
            </div>
          )}
          {paginatedProfiles.map((candidate) => (
            <button
              className={`candidate-row${candidate.risk !== "HIGH" ? " candidate-row--safe" : ""}`}
              key={candidate.candidate_id}
              onClick={() => openCandidate(candidate.candidate_id)}
            >
              <span><b className={`risk-pill risk-pill--${candidate.risk.toLowerCase()}`}>{candidate.risk}</b></span>
              <span className="case-title"><strong>{candidate.title}</strong><small>{candidate.detector.replaceAll("_", " ")}</small></span>
              <span><code>{candidate.entity_type}:{candidate.entity_id}</code></span>
              <span>{candidate.event_date ?? "—"}</span>
              <span className="money">{eur.format(Number(candidate.calculated_values.total_eur ?? 0))}</span>
              <span>{candidate.evidence_ids.length} sources</span>
              <span className="row-arrow">→</span>
            </button>
          ))}
        </div>

        {filteredProfiles.length > 0 && (
          <nav className="profile-pagination" aria-label="Audit profile pages">
            <button
              disabled={profilePage === 1}
              onClick={() => setProfilePage((page) => Math.max(1, page - 1))}
              type="button"
            >
              ← Previous
            </button>
            <div>
              {visibleProfilePages.map((page) => (
                <button
                  aria-current={profilePage === page ? "page" : undefined}
                  className={profilePage === page ? "profile-pagination__active" : ""}
                  key={page}
                  onClick={() => setProfilePage(page)}
                  type="button"
                >
                  {page}
                </button>
              ))}
            </div>
            <span>Page {profilePage} of {profilePageCount}</span>
            <button
              disabled={profilePage === profilePageCount}
              onClick={() => setProfilePage((page) => Math.min(profilePageCount, page + 1))}
              type="button"
            >
              Next →
            </button>
          </nav>
        )}
          </section>
        </>
      )}

      <section className="agent-strip" id="agents">
        <div>
          <div className="eyebrow">Planned investigation team</div>
          <h2>Five agents. One evidence contract.</h2>
        </div>
        <div className="agent-list">
          {["Vendor Investigator", "Accounting Examiner", "Control Investigator", "Skeptical Auditor", "Audit Lead"].map((agent, index) => (
            <div className="agent-chip" key={agent}><span>0{index + 1}</span>{agent}</div>
          ))}
        </div>
      </section>

      <footer className="site-footer">
        <span>Cortea Fraud Auditor · Hackathon build</span>
        <code>DuckDB proves · Cognee connects · OpenAI investigates</code>
      </footer>

      <EvidencePanel
        detail={selected}
        finding={finding}
        investigationJob={investigationJob}
        investigating={investigating}
        investigateError={investigateError}
        onInvestigate={investigate}
        onClose={() => setSelected(null)}
      />
      <BackendActivityPanel
        clientActivity={clientActivity}
        ingestionJob={ingestionJob}
        investigationJob={investigationJob}
      />
    </main>
  );
}
