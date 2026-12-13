import { useEffect, useState, type FormEvent } from "react";
import { AlignLeft, BookOpen, Download, FileText, ListChecks, MessageSquare, Play, Trash2 } from "lucide-react";
import {
  downloadDocument,
  getDocument,
  type AnalysisTask,
  type Finding,
  type Matter,
  type MatterDocument,
  type RedlineResult,
  type Report,
} from "../api";
import { DOC_TABS, href, type DocTab } from "../router";
import { DocumentAskPanel, DocumentSummaryPanel } from "./DocumentInsights";
import { FindingsPanel } from "./FindingsPanel";

const TAB_LABEL: Record<DocTab, string> = {
  summary: "Summary",
  ask: "Ask",
  review: "Review & findings",
  text: "Clause text",
};

const TAB_ICON: Record<DocTab, typeof FileText> = {
  summary: BookOpen,
  ask: MessageSquare,
  review: ListChecks,
  text: AlignLeft,
};

const TASKS: { value: AnalysisTask; label: string; hint: string }[] = [
  { value: "full_review", label: "Full review", hint: "Contract risk review plus the Indian corporate compliance checklist." },
  { value: "contract_review", label: "Contract review", hint: "Clause-by-clause commercial and statutory risk review." },
  { value: "compliance_check", label: "Compliance check", hint: "Checks against the compliance rule set only." },
  { value: "case_analysis", label: "Case analysis", hint: "Timeline, parties and evidence for litigation documents." },
];

type Props = {
  token: string;
  matter: Matter;
  doc: MatterDocument;
  tab: DocTab;
  findings: Finding[];
  docs: MatterDocument[];
  reports: Report[];
  canEdit: boolean;
  canReview: boolean;
  analyzing: boolean;
  redlines: Record<number, RedlineResult>;
  redliningId: number | null;
  onAnalyze: (doc: MatterDocument, task: AnalysisTask, party: string, redact: boolean) => Promise<void>;
  onDelete: (doc: MatterDocument) => Promise<void>;
  onReview: (findingId: number, decision: "accepted" | "rejected" | "edited", fix?: string) => Promise<void>;
  onRedline: (f: Finding) => Promise<void>;
};

export function DocumentPage(props: Props) {
  const { token, matter, doc, tab, findings, canEdit } = props;
  const [task, setTask] = useState<AnalysisTask>("full_review");
  const [party, setParty] = useState("");
  const [redact, setRedact] = useState(false);
  const [clauses, setClauses] = useState<MatterDocument["clauses"] | null>(null);
  const [preamble, setPreamble] = useState("");
  const [textError, setTextError] = useState("");
  const docFindings = findings.filter((f) => f.document_id === doc.id);
  const docReports = props.reports.filter((r) => r.document_id === doc.id);
  const needsText = !doc.ocr_required;

  useEffect(() => {
    setClauses(null);
  }, [doc.id]);

  useEffect(() => {
    if (tab !== "text" || clauses) return;
    getDocument(doc.id, token)
      .then((d) => {
        setClauses(d.clauses || []);
        setPreamble(d.preamble || "");
      })
      .catch((e) => setTextError(e instanceof Error ? e.message : "Could not load document text"));
  }, [tab, clauses, doc.id, token]);

  function handleRun(e: FormEvent) {
    e.preventDefault();
    void props.onAnalyze(doc, task, party, redact);
  }

  const tabHref = (t: DocTab) => href({ name: "document", matterId: matter.id, docId: doc.id, tab: t });

  return (
    <section className="workspace-wrap">
      <nav className="breadcrumb-trail" aria-label="Breadcrumb">
        <a href={href({ name: "matters" })}>Matters</a>
        <span aria-hidden="true">/</span>
        <a href={href({ name: "matter", matterId: matter.id, tab: "documents" })}>{matter.reference}</a>
        <span aria-hidden="true">/</span>
        <span aria-current="page">{doc.title}</span>
      </nav>

      <header className="page-header">
        <div>
          <h1 id="page-heading" tabIndex={-1}>
            {doc.title}
          </h1>
          <p className="page-meta">
            Version {doc.version} · {doc.clause_count} clauses · uploaded {new Date(doc.created_at).toLocaleDateString()}
          </p>
        </div>
        <div className="row-actions">
          <button className="ghost-btn" onClick={() => void downloadDocument(doc.id, doc.filename, token)}>
            <Download size={15} aria-hidden="true" /> Download
          </button>
          {canEdit && (
            <button className="ghost-btn danger" onClick={() => void props.onDelete(doc)}>
              <Trash2 size={15} aria-hidden="true" /> Delete
            </button>
          )}
        </div>
      </header>

      <nav className="section-tabs" aria-label="Document sections">
        {DOC_TABS.map((t) => {
          const Icon = TAB_ICON[t];
          return (
          <a key={t} href={tabHref(t)} aria-current={tab === t ? "page" : undefined}>
            <Icon size={15} aria-hidden="true" /> {TAB_LABEL[t]}
            {t === "review" && docFindings.length > 0 && <span className="count-pill">{docFindings.length}</span>}
          </a>
          );
        })}
      </nav>

      {!needsText && (tab === "summary" || tab === "ask") && (
        <div className="error-banner" role="alert">
          This document has no text layer. OCR is required before it can be summarised or questioned.
        </div>
      )}

      <div hidden={tab !== "summary" || !needsText}>
        <DocumentSummaryPanel token={token} matterId={matter.id} doc={doc} canGenerate={canEdit} />
      </div>
      <div hidden={tab !== "ask" || !needsText}>
        <DocumentAskPanel token={token} matterId={matter.id} doc={doc} />
      </div>

      {tab === "review" && (
        <div className="stack">
          <section className="panel-card" aria-labelledby="run-review-heading">
            <div className="panel-head">
              <div>
                <h2 id="run-review-heading">Run an AI review</h2>
                <p className="muted-note">
                  Findings are added below for a lawyer to accept, edit or reject. Each run also creates a draft report.
                </p>
              </div>
            </div>
            {canEdit ? (
              <form className="review-form" onSubmit={handleRun}>
                <label className="field">
                  <span>Review type</span>
                  <select value={task} onChange={(e) => setTask(e.target.value as AnalysisTask)} disabled={props.analyzing}>
                    {TASKS.map((t) => (
                      <option key={t.value} value={t.value}>
                        {t.label}
                      </option>
                    ))}
                  </select>
                  <small>{TASKS.find((t) => t.value === task)?.hint}</small>
                </label>
                <label className="field">
                  <span>Representing (optional)</span>
                  <input
                    placeholder="e.g. Founder, Buyer"
                    value={party}
                    onChange={(e) => setParty(e.target.value)}
                    disabled={props.analyzing}
                  />
                  <small>Risks are judged from this party's point of view.</small>
                </label>
                <label className="check-field">
                  <input
                    type="checkbox"
                    checked={redact}
                    onChange={(e) => setRedact(e.target.checked)}
                    disabled={props.analyzing}
                  />
                  <span>Redact personal data before sending the text to the AI model</span>
                </label>
                <div className="form-actions">
                  <button className="submit-button" type="submit" disabled={props.analyzing || doc.ocr_required}>
                    <Play size={15} aria-hidden="true" /> {props.analyzing ? "Running review..." : "Run review"}
                  </button>
                </div>
              </form>
            ) : (
              <p className="muted-note">You have view-only access to this matter, so you can't run reviews.</p>
            )}
          </section>

          <section aria-labelledby="doc-findings-heading">
            <h2 id="doc-findings-heading" className="section-title">
              Findings for this document
            </h2>
            <FindingsPanel
              findings={findings}
              docs={props.docs}
              matterId={matter.id}
              fixedDocId={doc.id}
              canAct={props.canReview && canEdit}
              redlines={props.redlines}
              redliningId={props.redliningId}
              onReview={props.onReview}
              onRedline={props.onRedline}
            />
          </section>

          {docReports.length > 0 && (
            <p className="muted-note">
              {docReports.length} report(s) for this document are in{" "}
              <a href={href({ name: "matter", matterId: matter.id, tab: "reports" })}>Reports</a>.
            </p>
          )}
        </div>
      )}

      {tab === "text" && (
        <section className="panel-card" aria-labelledby="text-heading">
          <h2 id="text-heading">Clause text</h2>
          {textError && (
            <div className="error-banner" role="alert">
              {textError}
            </div>
          )}
          {!clauses && !textError && <p className="muted-note">Loading text...</p>}
          {preamble && (
            <article className="clause-block">
              <h3>Preamble</h3>
              <p>{preamble}</p>
            </article>
          )}
          {clauses?.map((c) => (
            <article key={c.id} className="clause-block">
              <h3>
                <span className="mono-badge">{c.id}</span> {c.heading}
                {c.page_start ? <small> · page {c.page_start}</small> : null}
              </h3>
              <p>{c.text}</p>
            </article>
          ))}
        </section>
      )}
    </section>
  );
}
