import type { BootstrapResult, ProcessingJob } from "@/lib/api";

const stages = [
  { id: "file_upload", label: "File Upload", description: "Receive and verify source files" },
  { id: "file_mapping", label: "File Mapping", description: "Map formats and provenance" },
  { id: "entities_extracting", label: "Entities extracting", description: "Extract vendors and transactions" },
  { id: "sub_entities", label: "Setting up sub-entities", description: "Link ledgers, assets and controls" },
  { id: "building_profiles", label: "Building Profiles", description: "Run risk detectors" },
  { id: "profile_enrichment", label: "Profile Enrichment", description: "Persist reusable evidence profiles" },
];

export function ProcessingFlow({ job }: { job: ProcessingJob<BootstrapResult> }) {
  const currentIndex = stages.findIndex((stage) => stage.id === job.current_stage);
  const latestEvents = job.events.slice(-4).reverse();

  return (
    <section className="processing-flow" aria-live="polite">
      <div className="processing-flow__header">
        <div>
          <div className="eyebrow">Backend pipeline · {job.status}</div>
          <h2>{job.message}</h2>
        </div>
        <strong>{job.progress}%</strong>
      </div>
      <div className="progress-track"><span style={{ width: `${job.progress}%` }} /></div>
      <div className="pipeline-stages">
        {stages.map((stage, index) => {
          const completed = job.status === "completed" || index < currentIndex;
          const active = index === currentIndex && job.status !== "completed";
          return (
            <div
              className={`pipeline-stage${completed ? " pipeline-stage--complete" : ""}${active ? " pipeline-stage--active" : ""}`}
              key={stage.id}
            >
              <span className="pipeline-stage__number">{completed ? "✓" : index + 1}</span>
              <div><strong>{stage.label}</strong><small>{stage.description}</small></div>
            </div>
          );
        })}
      </div>
      <div className="pipeline-footer">
        <div className="pipeline-events">
          {latestEvents.map((event, index) => (
            <div key={`${event.timestamp}-${index}`}>
              <span />
              <p><strong>{event.message}</strong><small>{new Date(event.timestamp).toLocaleTimeString()}</small></p>
            </div>
          ))}
        </div>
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
