import type { CandidateDetail, Finding, ProcessingJob } from "@/lib/api";

const eur = new Intl.NumberFormat("en-DE", {
  style: "currency",
  currency: "EUR",
  maximumFractionDigits: 2,
});

type EvidencePanelProps = {
  detail: CandidateDetail | null;
  finding: Finding | null;
  investigationJob: ProcessingJob<Finding> | null;
  investigating: boolean;
  investigateError: string | null;
  onInvestigate: (candidateId: string) => void;
  onClose: () => void;
};

const statusTone: Record<Finding["status"], string> = {
  REJECTED: "status-dot--green",
  INDICATION: "status-dot--amber",
  CORROBORATED: "status-dot--red",
  PROVEN: "status-dot--red",
};

function effectRow(label: string, value: string | null) {
  if (value === null || value === undefined) return null;
  return (
    <div className="payment-row" key={label}>
      <div>
        <strong>{eur.format(Number(value))}</strong>
        <span>{label}</span>
      </div>
    </div>
  );
}

export function EvidencePanel({
  detail,
  finding,
  investigationJob,
  investigating,
  investigateError,
  onInvestigate,
  onClose,
}: EvidencePanelProps) {
  if (!detail) return null;
  const total = Number(detail.calculated_values.total_eur ?? 0);
  const threshold = Number(detail.calculated_values.approval_threshold_eur ?? 0);
  const calculatedValues = Object.entries(detail.calculated_values).filter(
    ([key]) => key !== "total_eur" && key !== "approval_threshold_eur",
  );

  return (
    <div className="panel-backdrop" role="presentation" onClick={onClose}>
      <aside className="evidence-panel" onClick={(event) => event.stopPropagation()}>
        <header className="evidence-panel__header">
          <div>
            <div className="eyebrow">Candidate investigation</div>
            <h2>{detail.title}</h2>
          </div>
          <button className="icon-button" onClick={onClose} aria-label="Close evidence panel">
            ×
          </button>
        </header>

        <section className="case-amount">
          <span>Aggregate exposure</span>
          <strong>{eur.format(total)}</strong>
          {threshold > 0 && (
            <small>
              {detail.calculated_values.payment_count} payments vs {eur.format(threshold)} control
            </small>
          )}
        </section>

        <section className="panel-section">
          <h3>Case context</h3>
          <div className="case-facts">
            <div><span>Detector</span><strong>{detail.detector.replaceAll("_", " ")}</strong></div>
            <div><span>Entity</span><strong>{detail.entity_type}:{detail.entity_id}</strong></div>
            <div><span>Event date</span><strong>{detail.event_date ?? "Not available"}</strong></div>
            <div><span>Workflow state</span><strong>{detail.status}</strong></div>
          </div>
          {calculatedValues.length > 0 && (
            <div className="signal-grid">
              {calculatedValues.map(([key, value]) => (
                <div key={key}>
                  <span>{key.replaceAll("_", " ")}</span>
                  <strong>{value === null ? "—" : String(value)}</strong>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="panel-section">
          <h3>Why it was selected</h3>
          <div className="rule-list">
            {detail.rule_ids.map((rule) => (
              <span className="rule-chip" key={rule}>{rule.replaceAll("_", " ")}</span>
            ))}
          </div>
        </section>

        {detail.payments.length > 0 && (
          <section className="panel-section">
            <h3>Payment sequence</h3>
            <div className="payment-list">
              {detail.payments.map((payment) => (
                <div className="payment-row" key={payment.payment_id}>
                  <div>
                    <strong>{eur.format(Number(payment.amount_eur))}</strong>
                    <span>{payment.payment_date} · {payment.vendor_name ?? payment.vendor_id}</span>
                    <small>{payment.document_number ?? "No document"} · {payment.reference ?? "No reference"} · {payment.user_id ?? "No user"}</small>
                  </div>
                  <code>{payment.source_id}</code>
                </div>
              ))}
            </div>
          </section>
        )}

        <section className="panel-section">
          <h3>Traceable evidence</h3>
          <div className="source-list">
            {detail.evidence.map((source) => (
              <details key={source.source_id}>
                <summary>
                  <span><b>{source.source_type.toUpperCase()}</b>{source.source_file}</span>
                  <code>
                    {source.line_number
                      ? `line ${source.line_number}`
                      : source.row_number
                        ? `row ${source.row_number}`
                        : `paragraph ${source.paragraph_number}`}
                  </code>
                </summary>
                <pre>{source.passage}</pre>
                <div className="source-meta">SHA-256 {source.file_hash}</div>
              </details>
            ))}
          </div>
        </section>

        {investigationJob && (
          <section className="panel-section agent-progress">
            <div className="agent-progress__heading">
              <div><h3>Live agent activity</h3><span>{investigationJob.message}</span></div>
              <strong>{investigationJob.progress}%</strong>
            </div>
            <div className="progress-track"><span style={{ width: `${investigationJob.progress}%` }} /></div>
            <div className="agent-timeline">
              {investigationJob.events.slice().reverse().map((event, index) => (
                <div key={`${event.timestamp}-${index}`}>
                  <span className="agent-timeline__dot" />
                  <article>
                    <small>{event.agent ?? "Backend"}{event.tool ? ` · ${event.tool.replaceAll("_", " ")}` : ""}</small>
                    <strong>{event.message}</strong>
                    {event.summary && <p>{event.summary}</p>}
                  </article>
                </div>
              ))}
            </div>
          </section>
        )}

        {finding && (
          <section className="panel-section">
            <h3>Agent verdict</h3>
            <div className="rule-list">
              <span className={`risk-pill risk-pill--${finding.risk.toLowerCase()}`}>{finding.risk}</span>
              <span className="rule-chip">{finding.status}</span>
            </div>
            <p>{finding.explanation}</p>
            <div className="payment-list">
              {effectRow("Net effect", finding.net_effect_eur)}
              {effectRow("VAT effect", finding.vat_effect_eur)}
              {effectRow("Cash effect", finding.cash_effect_eur)}
            </div>
            <div className="finding-evidence-grid">
              <div>
                <h3>Supporting sources</h3>
                {finding.evidence_ids.map((id) => <code key={id}>{id}</code>)}
              </div>
              <div>
                <h3>Counter-evidence</h3>
                {finding.counter_evidence_ids.length > 0
                  ? finding.counter_evidence_ids.map((id) => <code key={id}>{id}</code>)
                  : <span>None returned</span>}
              </div>
            </div>
            {finding.innocent_explanations.length > 0 && (
              <>
                <h3>Innocent explanations considered</h3>
                <ul>
                  {finding.innocent_explanations.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </>
            )}
            {finding.missing_evidence.length > 0 && (
              <>
                <h3>Evidence still missing</h3>
                <ul>
                  {finding.missing_evidence.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </>
            )}
          </section>
        )}

        {investigateError && (
          <div className="error-banner">
            <strong>Investigation error</strong>
            <span>{investigateError}</span>
          </div>
        )}

        <footer className="panel-footer">
          {finding ? (
            <>
              <span className={`status-dot ${statusTone[finding.status]}`} />
              Investigated by the agent team — verdict {finding.status}.
            </>
          ) : (
            <button
              className="primary-button"
              onClick={() => onInvestigate(detail.candidate_id)}
              disabled={investigating}
            >
              {investigating ? <span className="spinner" /> : <span className="button-icon">⚖</span>}
              {investigating ? "Agents investigating…" : "Investigate with agents"}
            </button>
          )}
        </footer>
      </aside>
    </div>
  );
}
