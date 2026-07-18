"use client";

import type { BootstrapResult, ProcessingJob } from "@/lib/api";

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

export function ProcessingFlow({ job }: { job: ProcessingJob<BootstrapResult> }) {
  const currentIndex = Math.max(
    0,
    stages.findIndex((stage) => stage.id === job.current_stage),
  );

  return (
    <section className="processing-flow processing-flow--simple" aria-live="polite">
      <div className="processing-flow__header">
        <div>
          <div className="eyebrow">Backend pipeline · {job.status}</div>
          <h2>{job.message}</h2>
        </div>
        <div className="processing-flow__summary">
          <strong
            className="processing-flow__percentage"
            style={{ color: `hsl(${8 + job.progress * 0.82} 82% 36%)` }}
          >
            {job.progress}%
          </strong>
          {job.result && <span className="processing-flow__ready">Ready</span>}
        </div>
      </div>

      <div className="pipeline-stages" aria-label="Processing stages">
        {stages.map((stage, index) => {
          const state = stageState(index, currentIndex, job.status);
          return (
            <article className={`pipeline-stage pipeline-stage--${state}`} key={stage.id}>
              <span className="pipeline-stage__icon"><StageIcon id={stage.id} /></span>
              <span className="pipeline-stage__copy">
                <small>{stateLabel(state)}</small>
                <strong>{stage.label}</strong>
              </span>
              <span className="pipeline-stage__state" aria-hidden="true">
                {state === "complete" ? "✓" : String(index + 1).padStart(2, "0")}
              </span>
            </article>
          );
        })}
      </div>

      {job.error && <div className="pipeline-error">{job.error}</div>}
    </section>
  );
}
