"use client";

import { useEffect, useState } from "react";

import type {
  BootstrapResult,
  Finding,
  ProcessingJob,
} from "@/lib/api";

export type ClientActivity = {
  kind: "upload" | "practice" | "investigation";
  stage: string;
  message: string;
  progress: number;
  startedAt: string;
  files?: number;
  loaded?: number;
  total?: number;
  transferPercent?: number;
};

type Props = {
  clientActivity: ClientActivity | null;
  ingestionJob: ProcessingJob<BootstrapResult> | null;
  investigationJob: ProcessingJob<Finding> | null;
};

const stageLabels: Record<string, string> = {
  preparing_upload: "Preparing upload",
  transferring_files: "Uploading documents",
  waiting_for_backend: "Backend accepting upload",
  file_upload: "Files received",
  file_mapping: "Parsing and mapping files",
  entities_extracting: "Extracting entities",
  sub_entities: "Linking sub-entities",
  building_profiles: "Building profiles",
  profile_enrichment: "Enriching profiles",
  candidate_context: "Loading candidate context",
  agent_orchestration: "Coordinating agents",
  agent_reasoning: "Agent calculating next step",
  specialist_review: "Specialist agent reviewing",
  evidence_retrieval: "Retrieving evidence",
  evidence_analysis: "Analyzing evidence",
  agent_synthesis: "Synthesizing assessments",
  evidence_guard: "Validating evidence",
  finding_ready: "Finding ready",
};

function bytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

export function BackendActivityPanel({
  clientActivity,
  ingestionJob,
  investigationJob,
}: Props) {
  const [collapsed, setCollapsed] = useState(false);
  const [now, setNow] = useState(Date.now());
  const job = clientActivity ? null : investigationJob ?? ingestionJob;

  useEffect(() => {
    if (!clientActivity && (!job || job.status === "completed" || job.status === "failed")) {
      return;
    }
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [clientActivity, job]);

  if (!clientActivity && !job) return null;

  const startedAt = clientActivity?.startedAt ?? job?.started_at ?? new Date().toISOString();
  const elapsedSeconds = Math.max(0, Math.floor((now - new Date(startedAt).getTime()) / 1000));
  const progress = clientActivity?.progress ?? job?.progress ?? 0;
  const stage = clientActivity?.stage ?? job?.current_stage ?? "pending";
  const message = clientActivity?.message ?? job?.message ?? "Waiting for backend";
  const status = clientActivity ? "running" : job?.status ?? "queued";
  const events = job?.events.slice(-5).reverse() ?? [];

  return (
    <aside className={`backend-monitor${collapsed ? " backend-monitor--collapsed" : ""}`} aria-live="polite">
      <header>
        <div>
          <span className={`backend-monitor__pulse backend-monitor__pulse--${status}`} />
          <strong>Agents activity</strong>
        </div>
        <button onClick={() => setCollapsed((value) => !value)} aria-label="Toggle backend activity">
          {collapsed ? "+" : "−"}
        </button>
      </header>
      {!collapsed && (
        <>
          <div className="backend-monitor__current">
            <small>{stageLabels[stage] ?? stage.replaceAll("_", " ")}</small>
            <strong>{message}</strong>
            <div className="backend-monitor__meta">
              <span>{status}</span><span>{elapsedSeconds}s elapsed</span><span>{progress}%</span>
            </div>
          </div>
          <div className="backend-monitor__track"><span style={{ width: `${progress}%` }} /></div>
          {clientActivity?.kind === "upload" && (
            <div className="backend-monitor__transfer">
              <span>{clientActivity.files} file(s)</span>
              {clientActivity.total && clientActivity.loaded !== undefined
                ? <span>{bytes(clientActivity.loaded)} / {bytes(clientActivity.total)} · {clientActivity.transferPercent ?? 0}%</span>
                : <span>Calculating payload…</span>}
            </div>
          )}
          {events.length > 0 && (
            <div className="backend-monitor__events">
              {events.map((event, index) => (
                <div key={`${event.timestamp}-${index}`}>
                  <span />
                  <p>
                    <strong>{event.message}</strong>
                    <small>{event.agent ?? stageLabels[event.stage] ?? "Backend"}</small>
                  </p>
                </div>
              ))}
            </div>
          )}
          {job?.error && <div className="backend-monitor__error">{job.error}</div>}
        </>
      )}
    </aside>
  );
}
