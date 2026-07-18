"use client";

import { useEffect, useMemo, useState } from "react";
import type { BootstrapResult, JobEvent, ProcessingJob } from "@/lib/api";

type StageId =
  | "file_upload"
  | "file_mapping"
  | "entities_extracting"
  | "sub_entities"
  | "building_profiles"
  | "profile_enrichment";

type Stage = {
  id: StageId;
  label: string;
  description: string;
  detail: string;
  source: string;
};

const stages: Stage[] = [
  {
    id: "file_upload",
    label: "File Upload",
    description: "Receive and verify source files",
    detail: "Checks the uploaded bundle, file integrity and supported formats before processing begins.",
    source: "Uploaded documents",
  },
  {
    id: "file_mapping",
    label: "File Mapping",
    description: "Map formats and provenance",
    detail: "Classifies every source and records how sheets, rows, pages and passages can be traced later.",
    source: "Verified files",
  },
  {
    id: "entities_extracting",
    label: "Entities extracting",
    description: "Extract vendors and transactions",
    detail: "Turns mapped records into vendors, payments and other normalized business entities.",
    source: "Mapped records",
  },
  {
    id: "sub_entities",
    label: "Setting up sub-entities",
    description: "Link ledgers, assets and controls",
    detail: "Connects extracted entities to ledgers, permissions, controls, assets and supporting evidence.",
    source: "Normalized entities",
  },
  {
    id: "building_profiles",
    label: "Building Profiles",
    description: "Run risk detectors",
    detail: "Builds auditable profiles and runs deterministic detectors across the linked evidence graph.",
    source: "Linked sub-entities",
  },
  {
    id: "profile_enrichment",
    label: "Profile Enrichment",
    description: "Persist reusable evidence profiles",
    detail: "Adds final evidence coverage, serializes reusable results and prepares the dossier for review.",
    source: "Risk profiles",
  },
];

const positions = [
  { gridColumn: 1, gridRow: 1 },
  { gridColumn: 2, gridRow: 1 },
  { gridColumn: 3, gridRow: 1 },
  { gridColumn: 3, gridRow: 2 },
  { gridColumn: 2, gridRow: 2 },
  { gridColumn: 1, gridRow: 2 },
];

function StageIcon({ id }: { id: StageId }) {
  if (id === "file_upload") {
    return (
      <svg aria-hidden="true" viewBox="0 0 48 48">
        <path d="M12 30v7h24v-7M24 31V10m0 0-8 8m8-8 8 8" />
        <path className="pipeline-node__icon-accent" d="M16 37h16" />
      </svg>
    );
  }
  if (id === "file_mapping") {
    return (
      <svg aria-hidden="true" viewBox="0 0 48 48">
        <rect x="7" y="8" width="13" height="11" rx="1" />
        <rect x="28" y="29" width="13" height="11" rx="1" />
        <path d="M20 13.5h8c5 0 7 4 7 8v7.5M13.5 19v7c0 5 4 8 9 8H28" />
        <circle className="pipeline-node__icon-accent" cx="35" cy="14" r="3" />
      </svg>
    );
  }
  if (id === "entities_extracting") {
    return (
      <svg aria-hidden="true" viewBox="0 0 48 48">
        <circle cx="24" cy="12" r="5" />
        <circle cx="11" cy="35" r="5" />
        <circle cx="37" cy="35" r="5" />
        <path d="m21 16-7 14m13-14 7 14M16 35h16" />
        <circle className="pipeline-node__icon-accent" cx="24" cy="25" r="3" />
      </svg>
    );
  }
  if (id === "sub_entities") {
    return (
      <svg aria-hidden="true" viewBox="0 0 48 48">
        <rect x="17" y="6" width="14" height="9" rx="1" />
        <rect x="4" y="33" width="12" height="9" rx="1" />
        <rect x="18" y="33" width="12" height="9" rx="1" />
        <rect x="32" y="33" width="12" height="9" rx="1" />
        <path d="M24 15v10M10 33v-8h28v8M24 25v8" />
        <path className="pipeline-node__icon-accent" d="M24 15v10" />
      </svg>
    );
  }
  if (id === "building_profiles") {
    return (
      <svg aria-hidden="true" viewBox="0 0 48 48">
        <rect x="7" y="6" width="34" height="36" rx="2" />
        <circle cx="18" cy="20" r="5" />
        <path d="M11 34c1-5 4-8 7-8s6 3 7 8m5-14h6m-6 6h6m-6 6h6" />
        <path className="pipeline-node__icon-accent" d="M30 32h6" />
      </svg>
    );
  }
  return (
    <svg aria-hidden="true" viewBox="0 0 48 48">
      <path d="M24 5 29 18l14 5-14 5-5 15-5-15-14-5 14-5 5-13Z" />
      <path d="m35 6 2 5 5 2-5 2-2 5-2-5-5-2 5-2 2-5Z" />
      <circle className="pipeline-node__icon-accent" cx="10" cy="38" r="3" />
    </svg>
  );
}

function stageState(
  index: number,
  currentIndex: number,
  status: ProcessingJob<BootstrapResult>["status"],
) {
  if (status === "completed" || index < currentIndex) return "complete";
  if (index === currentIndex && status === "failed") return "failed";
  if (index === currentIndex) return "active";
  return "pending";
}

function stateLabel(state: ReturnType<typeof stageState>) {
  if (state === "complete") return "Complete";
  if (state === "active") return "Processing now";
  if (state === "failed") return "Needs attention";
  return "Waiting";
}

function resultFacts(stageId: StageId, result: BootstrapResult | null) {
  if (!result) return [];
  if (stageId === "file_upload" || stageId === "file_mapping") {
    return [{ label: "Documents", value: result.documents_loaded }];
  }
  if (stageId === "entities_extracting") {
    return [
      { label: "Vendors", value: result.vendors_loaded },
      { label: "Payments", value: result.payments_loaded },
    ];
  }
  if (stageId === "building_profiles" || stageId === "profile_enrichment") {
    return [{ label: "Candidates", value: result.candidates_created }];
  }
  return [];
}

function metricFacts(events: JobEvent[]) {
  const metrics = events.reduce<Record<string, number>>(
    (current, event) => ({ ...current, ...(event.metrics ?? {}) }),
    {},
  );
  return Object.entries(metrics).map(([label, value]) => ({
    label: label.replaceAll("_", " "),
    value,
  }));
}

export function ProcessingFlow({ job }: { job: ProcessingJob<BootstrapResult> }) {
  const currentIndex = Math.max(
    0,
    stages.findIndex((stage) => stage.id === job.current_stage),
  );
  const [collapsed, setCollapsed] = useState(false);
  const [selectedStageId, setSelectedStageId] = useState<StageId | null>(
    stages[currentIndex]?.id ?? "file_upload",
  );

  useEffect(() => {
    const activeStage = stages.find((stage) => stage.id === job.current_stage);
    if (activeStage) setSelectedStageId(activeStage.id);
  }, [job.current_stage]);

  const selectedIndex = stages.findIndex((stage) => stage.id === selectedStageId);
  const selectedStage = stages[selectedIndex] ?? stages[currentIndex] ?? stages[0];
  const selectedState = stageState(selectedIndex, currentIndex, job.status);
  const selectedEvents = useMemo(
    () => job.events.filter((event) => event.stage === selectedStage.id),
    [job.events, selectedStage.id],
  );
  const selectedFacts = [
    ...resultFacts(selectedStage.id, job.result),
    ...metricFacts(selectedEvents),
  ].filter(
    (fact, index, all) =>
      all.findIndex(
        (candidate) => candidate.label.toLowerCase() === fact.label.toLowerCase(),
      ) === index,
  );

  return (
    <section
      className={`processing-flow${collapsed ? " processing-flow--collapsed" : ""}`}
      aria-live="polite"
    >
      <div className="processing-flow__header">
        <div>
          <div className="eyebrow">Backend pipeline · {job.status}</div>
          <h2>{job.message}</h2>
        </div>
        <div className="processing-flow__controls">
          <strong>{job.progress}%</strong>
          <button
            aria-expanded={!collapsed}
            aria-label={collapsed ? "Expand processing map" : "Collapse processing map"}
            onClick={() => setCollapsed((value) => !value)}
            type="button"
          >
            {collapsed ? "Open map" : "Collapse map"}
            <span aria-hidden="true">{collapsed ? "+" : "−"}</span>
          </button>
        </div>
      </div>

      <div className="progress-track"><span style={{ width: `${job.progress}%` }} /></div>

      {collapsed ? (
        <div className="pipeline-compact" aria-label="Processing stages">
          {stages.map((stage, index) => {
            const state = stageState(index, currentIndex, job.status);
            return (
              <button
                className={`pipeline-compact__stage pipeline-compact__stage--${state}`}
                key={stage.id}
                onClick={() => {
                  setSelectedStageId(stage.id);
                  setCollapsed(false);
                }}
                title={`${stage.label}: ${stateLabel(state)}`}
                type="button"
              >
                <span>{state === "complete" ? "✓" : index + 1}</span>
                <strong>{stage.label}</strong>
              </button>
            );
          })}
        </div>
      ) : (
        <>
          <div className="pipeline-graph" aria-label="Interactive processing map">
            <div className="pipeline-graph__legend">
              <span><i className="pipeline-key pipeline-key--active" /> Processing</span>
              <span><i className="pipeline-key pipeline-key--complete" /> Complete</span>
              <span><i className="pipeline-key" /> Waiting</span>
            </div>
            <div className="pipeline-graph__canvas">
              <svg
                aria-hidden="true"
                className="pipeline-graph__route"
                preserveAspectRatio="none"
                viewBox="0 0 1000 450"
              >
                <path d="M160 112 H840 V338 H160" pathLength="100" />
                <path
                  className="pipeline-graph__route-progress"
                  d="M160 112 H840 V338 H160"
                  pathLength="100"
                  style={{ strokeDasharray: `${job.progress} 100` }}
                />
              </svg>

              {stages.map((stage, index) => {
                const state = stageState(index, currentIndex, job.status);
                const selected = stage.id === selectedStageId;
                const stageEvents = job.events.filter((event) => event.stage === stage.id);
                const latestStageEvent = stageEvents.at(-1);
                return (
                  <button
                    aria-expanded={selected}
                    className={`pipeline-node pipeline-node--${state}${selected ? " pipeline-node--selected" : ""}`}
                    key={stage.id}
                    onClick={() =>
                      setSelectedStageId((current) => current === stage.id ? null : stage.id)
                    }
                    style={positions[index]}
                    type="button"
                  >
                    <span className="pipeline-node__step">
                      {state === "complete" ? "✓" : String(index + 1).padStart(2, "0")}
                    </span>
                    <span className="pipeline-node__icon"><StageIcon id={stage.id} /></span>
                    <span className="pipeline-node__copy">
                      <small>{stateLabel(state)}</small>
                      <strong>{stage.label}</strong>
                      <em>{stage.description}</em>
                    </span>
                    <span className="pipeline-node__expand" aria-hidden="true">
                      {selected ? "−" : "+"}
                    </span>
                    {selected && (
                      <span className="pipeline-node__inline-detail">
                        <span>
                          <small>Latest backend output</small>
                          <strong>{latestStageEvent?.message ?? "Waiting for this stage to start"}</strong>
                        </span>
                        <span>
                          <small>Input lineage</small>
                          <strong>{stage.source}</strong>
                        </span>
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>

          {selectedStageId ? <div className={`pipeline-inspector pipeline-inspector--${selectedState}`}>
            <div className="pipeline-inspector__heading">
              <span><StageIcon id={selectedStage.id} /></span>
              <div>
                <small>Stage {selectedIndex + 1} of {stages.length} · {stateLabel(selectedState)}</small>
                <h3>{selectedStage.label}</h3>
                <p>{selectedStage.detail}</p>
              </div>
            </div>
            <div className="pipeline-inspector__data">
              <div>
                <small>Input lineage</small>
                <strong>{selectedStage.source}</strong>
              </div>
              <div>
                <small>Backend events</small>
                <strong>{selectedEvents.length}</strong>
              </div>
              {selectedFacts.map((fact) => (
                <div key={fact.label}>
                  <small>{fact.label}</small>
                  <strong>{fact.value}</strong>
                </div>
              ))}
            </div>
            <div className="pipeline-inspector__events">
              {selectedEvents.length ? selectedEvents.slice(-3).reverse().map((event, index) => (
                <div key={`${event.timestamp}-${index}`}>
                  <span />
                  <p>
                    <strong>{event.message}</strong>
                    <small>{new Date(event.timestamp).toLocaleTimeString()}</small>
                  </p>
                </div>
              )) : (
                <p className="pipeline-inspector__empty">This stage has not emitted a backend event yet.</p>
              )}
            </div>
          </div> : null}
        </>
      )}

      <div className="pipeline-footer">
        {job.result && (
          <div className="pipeline-result">
            <strong>{job.result.cached ? "Reused existing data" : "New data prepared"}</strong>
            <span>{job.result.documents_loaded} documents</span>
            <span>{job.result.payments_loaded} payments</span>
            <span>{job.result.candidates_created} candidates</span>
          </div>
        )}
      </div>
      {job.error && <div className="pipeline-error">{job.error}</div>}
    </section>
  );
}
