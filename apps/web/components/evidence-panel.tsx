"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import {
  api,
  type CandidateDetail,
  type DocumentPreview,
  type Evidence,
  type Finding,
  type ProcessingJob,
} from "@/lib/api";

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

type ChatEntry = {
  id: string;
  role: "user" | "assistant";
  content: string;
  evidenceIds: string[];
  followUpQuestions: string[];
};

const starterQuestions = [
  "Why was this candidate selected?",
  "What evidence supports and challenges this case?",
  "What information is still missing?",
];

const profileStarterQuestions = [
  "Why does this profile have its current risk classification?",
  "What evidence supports this classification?",
  "What activity should continue to be monitored?",
];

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

function evidenceLocation(source: Evidence) {
  if (source.page) return `Page ${source.page}`;
  if (source.sheet) return `${source.sheet}${source.cell ? ` · ${source.cell}` : ""}`;
  if (source.row_number) return `Row ${source.row_number}`;
  if (source.line_number) return `Line ${source.line_number}`;
  if (source.paragraph_number) return `Paragraph ${source.paragraph_number}`;
  return "Document level";
}

function readableLabel(value: string) {
  return value.replaceAll("_", " ").toLowerCase();
}

function entityLabel(detail: CandidateDetail) {
  return `${detail.entity_type}:${detail.entity_id}`;
}

function selectionSummary(detail: CandidateDetail, isSafeProfile: boolean) {
  const values = detail.calculated_values;
  const paymentCount = Number(values.payment_count ?? detail.payments.length);
  const total = Number(values.total_eur ?? 0);
  const threshold = Number(values.approval_threshold_eur ?? 0);
  const paymentReference = values.payment_reference;

  if (detail.detector === "payment_splitting" && paymentCount > 0) {
    const date = detail.event_date ? ` on ${detail.event_date}` : "";
    const vendorName = detail.payments.find((payment) => payment.vendor_name)?.vendor_name;
    const connectedEntity = vendorName ? `${vendorName} (${entityLabel(detail)})` : entityLabel(detail);
    const controlComparison = threshold > 0 && total > 0
      ? ` Each payment remained below the ${eur.format(threshold)} approval control, while their combined exposure reached ${eur.format(total)}.`
      : total > 0
        ? ` Their combined exposure reached ${eur.format(total)}.`
        : "";
    const sharedReference = paymentReference
      ? ` The transactions also share payment reference ${String(paymentReference)}.`
      : "";
    return `Selected because ${paymentCount} payments are connected to ${connectedEntity}${date}.${controlComparison}${sharedReference}`;
  }

  if (isSafeProfile) {
    const evidence = detail.evidence.length === 1 ? "1 traceable source" : `${detail.evidence.length} traceable sources`;
    const activity = detail.payments.length === 1 ? "1 linked transaction" : `${detail.payments.length} linked transactions`;
    return `This ${detail.risk.toLowerCase()}-risk profile was classified by control screening after reviewing ${activity} and ${evidence}. The rules below explain the signals retained for ongoing review.`;
  }

  const matchedRules = detail.rule_ids.slice(0, 3).map(readableLabel);
  const additionalRuleCount = detail.rule_ids.length - matchedRules.length;
  const ruleSummary = matchedRules.length > 0
    ? ` after matching ${matchedRules.join(", ")}${additionalRuleCount > 0 ? ` and ${additionalRuleCount} additional rule${additionalRuleCount === 1 ? "" : "s"}` : ""}`
    : "";
  const sources = detail.evidence.length === 1 ? "1 source" : `${detail.evidence.length} sources`;
  return `The ${readableLabel(detail.detector)} detector selected ${entityLabel(detail)}${ruleSummary}. The dossier connects this signal to ${sources} for verification.`;
}

function ReferenceLink({ id, onOpen }: { id: string; onOpen: (id: string) => void }) {
  return (
    <button className="reference-link" type="button" onClick={() => onOpen(id)}>
      <code>{id}</code><span aria-hidden="true">↗</span>
    </button>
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
  const [activeSourceId, setActiveSourceId] = useState<string | null>(null);
  const [activeSource, setActiveSource] = useState<Evidence | null>(null);
  const [activePreview, setActivePreview] = useState<DocumentPreview | null>(null);
  const [referenceLoading, setReferenceLoading] = useState(false);
  const [referenceError, setReferenceError] = useState<string | null>(null);
  const [chatThreads, setChatThreads] = useState<Record<string, ChatEntry[]>>({});
  const [chatInput, setChatInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [chatOpen, setChatOpen] = useState(false);
  const requestSequence = useRef(0);
  const previewMatchRef = useRef<HTMLElement | null>(null);
  const referenceIds = useMemo(() => Array.from(new Set([
    ...(detail?.evidence.map((source) => source.source_id) ?? []),
    ...(detail?.payments.map((payment) => payment.source_id) ?? []),
    ...(finding?.evidence_ids ?? []),
    ...(finding?.counter_evidence_ids ?? []),
  ])), [detail, finding]);

  useEffect(() => {
    requestSequence.current += 1;
    setActiveSourceId(null);
    setActiveSource(null);
    setActivePreview(null);
    setReferenceError(null);
    setReferenceLoading(false);
    setChatInput("");
    setChatError(null);
    setChatLoading(false);
    setChatOpen(false);
  }, [detail?.candidate_id]);

  useEffect(() => {
    if (!activePreview) return;
    const frame = window.requestAnimationFrame(() => {
      previewMatchRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [activePreview]);

  async function openReference(sourceId: string) {
    const sequence = ++requestSequence.current;
    setActiveSourceId(sourceId);
    setChatOpen(false);
    setActivePreview(null);
    setReferenceError(null);
    const loaded = detail?.evidence.find((source) => source.source_id === sourceId);
    setActiveSource(null);
    setReferenceLoading(true);
    try {
      const [source, preview] = await Promise.all([
        loaded ? Promise.resolve(loaded) : api.evidence(sourceId),
        api.evidencePreview(sourceId),
      ]);
      if (sequence === requestSequence.current) {
        setActiveSource(source);
        setActivePreview(preview);
      }
    } catch (reason) {
      if (sequence === requestSequence.current) {
        setReferenceError(reason instanceof Error ? reason.message : "Could not load reference");
      }
    } finally {
      if (sequence === requestSequence.current) setReferenceLoading(false);
    }
  }

  function closeReference() {
    requestSequence.current += 1;
    setActiveSourceId(null);
    setActiveSource(null);
    setActivePreview(null);
    setReferenceError(null);
    setReferenceLoading(false);
  }

  function navigateReference(offset: number) {
    if (!activeSourceId || referenceIds.length === 0) return;
    const current = referenceIds.indexOf(activeSourceId);
    const next = (Math.max(current, 0) + offset + referenceIds.length) % referenceIds.length;
    void openReference(referenceIds[next]);
  }

  async function sendChat(question?: string) {
    if (!detail || chatLoading) return;
    const message = (question ?? chatInput).trim();
    if (!message) return;
    const candidateId = detail.candidate_id;
    const currentThread = chatThreads[candidateId] ?? [];
    const userEntry: ChatEntry = {
      id: `${Date.now()}-user`,
      role: "user",
      content: message,
      evidenceIds: [],
      followUpQuestions: [],
    };
    setChatThreads((threads) => ({
      ...threads,
      [candidateId]: [...(threads[candidateId] ?? []), userEntry],
    }));
    setChatInput("");
    setChatError(null);
    setChatLoading(true);
    try {
      const answer = await api.chat(
        candidateId,
        message,
        currentThread.map(({ role, content }) => ({ role, content })),
      );
      const assistantEntry: ChatEntry = {
        id: `${Date.now()}-assistant`,
        role: "assistant",
        content: answer.answer,
        evidenceIds: answer.evidence_ids,
        followUpQuestions: answer.follow_up_questions,
      };
      setChatThreads((threads) => ({
        ...threads,
        [candidateId]: [...(threads[candidateId] ?? []), assistantEntry],
      }));
    } catch (reason) {
      setChatError(reason instanceof Error ? reason.message : "Case agent could not answer");
    } finally {
      setChatLoading(false);
    }
  }

  if (!detail) return null;
  const isSafeProfile = detail.status === "CLEARED" || detail.status === "MONITORING";
  const total = Number(detail.calculated_values.total_eur ?? 0);
  const threshold = Number(detail.calculated_values.approval_threshold_eur ?? 0);
  const calculatedValues = Object.entries(detail.calculated_values).filter(
    ([key]) => key !== "total_eur" && key !== "approval_threshold_eur",
  );
  const summary = selectionSummary(detail, isSafeProfile);

  return (
    <div className="panel-backdrop" role="presentation" onClick={onClose}>
      <aside
        className={`evidence-panel${chatOpen ? " evidence-panel--chat" : ""}${activeSourceId ? " evidence-panel--reference" : ""}`}
        onClick={(event) => event.stopPropagation()}
      >
        <header className="evidence-panel__header">
          <div>
            <div className="eyebrow">{isSafeProfile ? "Control-screened profile" : "Candidate investigation"}</div>
            <h2>{detail.title}</h2>
          </div>
          <div className="evidence-panel__actions">
            <button
              className="ask-agent-button"
              type="button"
              onClick={() => {
                const nextValue = !chatOpen;
                if (nextValue) closeReference();
                setChatOpen(nextValue);
              }}
            >
              {chatOpen ? "Close chat" : "Ask agent"} <span>✦</span>
            </button>
            <button className="icon-button" onClick={onClose} aria-label="Close evidence panel">
              ×
            </button>
          </div>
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
          <h3>{isSafeProfile ? "Why it received this classification" : "Why it was selected"}</h3>
          <p className="selection-summary">{summary}</p>
          <div className="rule-list">
            {detail.rule_ids.map((rule) => (
              <span className="rule-chip" key={rule}>{rule.replaceAll("_", " ")}</span>
            ))}
          </div>
        </section>

        <section className="connection-sidebar" aria-label="Case connection trace">
          <header className="connection-sidebar__header">
            <div>
              <div className="eyebrow">Traceability map</div>
              <h3>Connected evidence</h3>
              <p>Follow the path from the detector signal to every supporting record.</p>
            </div>
            <span className={`risk-pill risk-pill--${detail.risk.toLowerCase()}`}>{detail.risk}</span>
          </header>

          <div className="connection-sidebar__stats">
            <div><strong>1</strong><span>Entity</span></div>
            <div><strong>{detail.payments.length}</strong><span>Transactions</span></div>
            <div><strong>{detail.evidence.length}</strong><span>Sources</span></div>
          </div>

          <div className="connection-trace">
            <article className="connection-node connection-node--candidate">
              <small>01 · Candidate</small>
              <strong>{detail.title}</strong>
              <code>{detail.candidate_id}</code>
            </article>

            <article className="connection-node">
              <small>02 · Detector</small>
              <strong>{readableLabel(detail.detector)}</strong>
              <span>{detail.status} workflow state</span>
            </article>

            <article className="connection-node">
              <small>03 · Entity</small>
              <strong>{entityLabel(detail)}</strong>
              <span>{detail.event_date ?? "No event date available"}</span>
            </article>

            <article className="connection-node">
              <small>04 · Linked activity</small>
              <strong>{detail.payments.length === 1 ? "1 transaction" : `${detail.payments.length} transactions`}</strong>
              <span>{total > 0 ? `${eur.format(total)} aggregate exposure` : "Profile-level screening"}</span>
              {detail.payments.length > 0 && (
                <div className="connection-activity-list">
                  {detail.payments.slice(0, 5).map((payment) => (
                    <button type="button" key={payment.payment_id} onClick={() => void openReference(payment.source_id)}>
                      <span>{payment.payment_id}</span>
                      <strong>{eur.format(Number(payment.amount_eur))}</strong>
                      <small>{payment.reference ?? payment.document_number ?? payment.source_id}</small>
                    </button>
                  ))}
                  {detail.payments.length > 5 && <span>+{detail.payments.length - 5} more transactions</span>}
                </div>
              )}
            </article>

            <article className="connection-node connection-node--rules">
              <small>05 · Control rules</small>
              <strong>{detail.rule_ids.length === 1 ? "1 matched rule" : `${detail.rule_ids.length} matched rules`}</strong>
              <div>
                {detail.rule_ids.slice(0, 4).map((rule) => <span key={rule}>{readableLabel(rule)}</span>)}
                {detail.rule_ids.length > 4 && <span>+{detail.rule_ids.length - 4} more</span>}
              </div>
            </article>

            {finding && (
              <article className="connection-node">
                <small>06 · Agent finding</small>
                <strong>{finding.status}</strong>
                <span>{finding.evidence_ids.length} supporting · {finding.counter_evidence_ids.length} counter-evidence</span>
              </article>
            )}

            <article className="connection-node connection-node--sources">
              <small>{finding ? "07" : "06"} · Source records</small>
              <strong>{detail.evidence.length === 1 ? "1 navigable source" : `${detail.evidence.length} navigable sources`}</strong>
              <div className="connection-source-list">
                {detail.evidence.slice(0, 8).map((source) => (
                  <button
                    className={activeSourceId === source.source_id ? "connection-source connection-source--active" : "connection-source"}
                    type="button"
                    key={source.source_id}
                    onClick={() => void openReference(source.source_id)}
                  >
                    <span>{source.source_file.split("/").at(-1) ?? source.source_file}</span>
                    <small>{evidenceLocation(source)} · {source.source_id}</small>
                    <b aria-hidden="true">↗</b>
                  </button>
                ))}
                {detail.evidence.length > 8 && <span className="connection-source-list__more">+{detail.evidence.length - 8} additional sources in the evidence section</span>}
                {detail.evidence.length === 0 && <span className="connection-source-list__empty">No source record is linked yet.</span>}
              </div>
            </article>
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
                  <ReferenceLink id={payment.source_id} onOpen={openReference} />
                </div>
              ))}
            </div>
          </section>
        )}

        <section className="panel-section">
          <h3>Traceable evidence</h3>
          <div className="source-list">
            {detail.evidence.map((source) => (
              <details id={`source-${source.source_id}`} key={source.source_id}>
                <summary>
                  <span><b>{source.source_type.toUpperCase()}</b>{source.source_file}</span>
                  <button
                    className="source-preview-trigger"
                    type="button"
                    onClick={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      void openReference(source.source_id);
                    }}
                  >
                    {source.source_id} · {evidenceLocation(source)} ↗
                  </button>
                </summary>
                <pre>{source.passage}</pre>
                <div className="source-meta">
                  <button type="button" onClick={() => void openReference(source.source_id)}>
                    Open original document preview ↗
                  </button>
                  <span>SHA-256 {source.file_hash}</span>
                </div>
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
                {finding.evidence_ids.map((id) => (
                  <ReferenceLink id={id} onOpen={openReference} key={id} />
                ))}
              </div>
              <div>
                <h3>Counter-evidence</h3>
                {finding.counter_evidence_ids.length > 0
                  ? finding.counter_evidence_ids.map((id) => (
                    <ReferenceLink id={id} onOpen={openReference} key={id} />
                  ))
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

        <section className="panel-section case-chat" id={`case-chat-${detail.candidate_id}`}>
          <div className="case-chat__heading">
            <div>
              <div className="eyebrow">Case assistant</div>
              <h3>{isSafeProfile ? "Ask about this audit profile" : "Ask about this possible fraud"}</h3>
              <p>The agent answers from this dossier and links every available source.</p>
            </div>
            <div className="case-chat__heading-actions">
              <span className={chatLoading ? "case-chat__status case-chat__status--busy" : "case-chat__status"}>
                {chatLoading ? "Agent reading evidence" : "Ready"}
              </span>
              <button type="button" onClick={() => setChatOpen(false)} aria-label="Close case chat">×</button>
            </div>
          </div>

          <div className="case-chat__messages">
            {(chatThreads[detail.candidate_id] ?? []).length === 0 && (
              <div className="case-chat__empty">
                <strong>What would you like to clarify?</strong>
                <span>Ask about amounts, controls, missing evidence or innocent explanations.</span>
                <div>
                  {(isSafeProfile ? profileStarterQuestions : starterQuestions).map((question) => (
                    <button type="button" key={question} onClick={() => void sendChat(question)}>
                      {question}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {(chatThreads[detail.candidate_id] ?? []).map((message) => (
              <article className={`case-chat__message case-chat__message--${message.role}`} key={message.id}>
                <small>{message.role === "user" ? "You" : "Case Assistant"}</small>
                <p>{message.content}</p>
                {message.evidenceIds.length > 0 && (
                  <div className="case-chat__references">
                    <span>Sources</span>
                    {message.evidenceIds.map((id) => (
                      <ReferenceLink id={id} onOpen={openReference} key={id} />
                    ))}
                  </div>
                )}
                {message.followUpQuestions.length > 0 && (
                  <div className="case-chat__followups">
                    {message.followUpQuestions.map((question) => (
                      <button type="button" key={question} onClick={() => void sendChat(question)}>
                        {question}
                      </button>
                    ))}
                  </div>
                )}
              </article>
            ))}
            {chatLoading && (
              <div className="case-chat__thinking"><span className="spinner" /> Agent is checking the candidate and its evidence…</div>
            )}
          </div>

          {chatError && <div className="case-chat__error">{chatError}</div>}
          <form
            className="case-chat__composer"
            onSubmit={(event) => { event.preventDefault(); void sendChat(); }}
          >
            <textarea
              value={chatInput}
              onChange={(event) => setChatInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void sendChat();
                }
              }}
              placeholder="Ask a question about this candidate…"
              rows={2}
              maxLength={4000}
              disabled={chatLoading}
            />
            <button type="submit" disabled={chatLoading || !chatInput.trim()} aria-label="Send question">
              {chatLoading ? <span className="spinner" /> : "→"}
            </button>
          </form>
          <small className="case-chat__disclaimer">Answers are limited to available dossier evidence and do not replace auditor judgment.</small>
        </section>

        {investigateError && (
          <div className="error-banner">
            <strong>Investigation error</strong>
            <span>{investigateError}</span>
          </div>
        )}

        {activeSourceId && (
          <section className="document-preview" aria-label="Source document preview">
            <header>
              <div>
                <div className="eyebrow">Source document</div>
                <strong>{activeSource?.source_file ?? activeSourceId}</strong>
                <small>{activeSourceId}</small>
              </div>
              <nav aria-label="Reference navigation">
                <button type="button" onClick={() => navigateReference(-1)} aria-label="Previous reference">←</button>
                <span>{Math.max(referenceIds.indexOf(activeSourceId) + 1, 1)} / {referenceIds.length}</span>
                <button type="button" onClick={() => navigateReference(1)} aria-label="Next reference">→</button>
                <button className="document-preview__close" type="button" onClick={closeReference} aria-label="Close document preview">×</button>
              </nav>
            </header>
            {referenceLoading && <div className="document-preview__loading"><span className="spinner" /> Reading document and locating evidence…</div>}
            {referenceError && <div className="document-preview__error">{referenceError}</div>}
            {activeSource && activePreview && (
              <div className="document-preview__body">
                <div className="document-preview__facts">
                  <span>{activeSource.source_type.toUpperCase()}</span>
                  <div><small>Identified location</small><strong>{evidenceLocation(activeSource)}</strong></div>
                  <div><small>Provenance</small><code>{activeSource.source_id}</code></div>
                </div>
                {activeSource.source_type === "pdf" ? (
                  <>
                    <div className="document-preview__match">
                      <small>Evidence identified on page {activeSource.page ?? 1}</small>
                      <p>{activeSource.passage}</p>
                    </div>
                    <div className="document-preview__pdf-frame">
                      <iframe
                        src={`${api.sourceDocumentUrl(activeSource.source_id, true)}#page=${activeSource.page ?? 1}&view=FitH`}
                        title={`Preview of ${activeSource.source_file}`}
                      />
                    </div>
                  </>
                ) : activeSource.source_type === "docx" ? (
                  <div className="document-preview__word-canvas">
                    <article className="document-preview__word-page">
                      <header>
                        <small>Document preview</small>
                        <span>{activeSource.source_file.split("/").at(-1)}</span>
                      </header>
                      {activePreview.lines.map((line, index) => (
                        <p
                          className={line.highlighted ? "document-preview__word-match" : ""}
                          id={line.highlighted ? `preview-match-${activeSource.source_id}` : undefined}
                          key={`${line.label}-${index}`}
                          ref={(element) => {
                            if (line.highlighted) previewMatchRef.current = element;
                          }}
                        >
                          {line.content}
                          {line.highlighted && <mark>Evidence identified</mark>}
                        </p>
                      ))}
                      <footer>Source document · {activeSource.file_hash.slice(0, 12)}</footer>
                    </article>
                  </div>
                ) : (
                  <div className="document-preview__sheet" aria-label="Document context with highlighted evidence">
                    <div className="document-preview__sheet-bar">
                      <span>{activeSource.source_file}</span>
                      <code>{evidenceLocation(activeSource)}</code>
                    </div>
                    <ol className="document-preview__lines">
                      {activePreview.lines.map((line, index) => (
                        <li
                          className={line.highlighted ? "document-preview__line--highlighted" : ""}
                          key={`${line.label}-${index}`}
                          ref={(element) => {
                            if (line.highlighted) previewMatchRef.current = element;
                          }}
                        >
                          <span>{line.label}</span>
                          <code>{line.content || " "}</code>
                          {line.highlighted && <b>Matched evidence</b>}
                        </li>
                      ))}
                    </ol>
                  </div>
                )}
                {activePreview.truncated && (
                  <p className="document-preview__context-note">Showing the surrounding context. Open the original to inspect the complete document.</p>
                )}
                <footer>
                  <span>SHA-256<br />{activeSource.file_hash}</span>
                  <a href={api.sourceDocumentUrl(activeSource.source_id)} target="_blank" rel="noreferrer">
                    Download source file ↗
                  </a>
                </footer>
              </div>
            )}
          </section>
        )}

        <footer className="panel-footer">
          {isSafeProfile ? (
            <>
              <span className={`status-dot ${detail.risk === "LOW" ? "status-dot--green" : "status-dot--amber"}`} />
              {detail.risk === "LOW"
                ? "Control screening completed — no material detector signal."
                : "Monitoring profile — elevated activity without a hard control breach."}
            </>
          ) : finding ? (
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
