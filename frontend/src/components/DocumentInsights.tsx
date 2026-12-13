import { useEffect, useState, type FormEvent } from "react";
import { BookOpen, RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import {
  askDocument,
  generateDocumentSummary,
  getDocumentSummary,
  type DocumentAnswer,
  type DocumentSummary,
  type LawMode,
  type MatterDocument,
  type SummarySection,
} from "../api";

const TOP_RISKS = 3;

function Refs({ refs }: { refs: string[] }) {
  if (!refs.length) return null;
  return (
    <span className="insight-refs" aria-label={`Clauses ${refs.join(", ")}`}>
      {refs.map((r) => (
        <span key={r} className="mono-badge">
          {r}
        </span>
      ))}
    </span>
  );
}

function Section({ label, section }: { label: string; section: SummarySection }) {
  return (
    <div className="insight-field">
      <h3 className="field-label">{label}</h3>
      <p>
        {section.text} <Refs refs={section.clause_refs} />
      </p>
    </div>
  );
}

export function DocumentSummaryPanel({
  token,
  matterId,
  doc,
  canGenerate,
}: {
  token: string;
  matterId: number;
  doc: MatterDocument;
  canGenerate: boolean;
}) {
  const [summary, setSummary] = useState<DocumentSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState("");
  const [showAllRisks, setShowAllRisks] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    getDocumentSummary(matterId, doc.id, token)
      .then((res) => active && setSummary(res.summary))
      .catch((e) => active && setError(e instanceof Error ? e.message : "Could not load summary"))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [matterId, doc.id, token]);

  async function handleGenerate() {
    setGenerating(true);
    setError("");
    try {
      setSummary((await generateDocumentSummary(matterId, doc.id, token)).summary);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Summary generation failed");
    } finally {
      setGenerating(false);
    }
  }

  return (
    <section className="panel-card" aria-labelledby="summary-heading" aria-busy={loading || generating}>
      <div className="panel-head">
        <div>
          <h2 id="summary-heading">Plain-English summary</h2>
          <p className="muted-note">
            {summary
              ? `Generated ${new Date(summary.generated_at).toLocaleString()}`
              : "Parties, term, payment, obligations, termination and the main risks on one page."}
          </p>
        </div>
        {canGenerate && (
          <button className="submit-button" disabled={generating} onClick={() => void handleGenerate()}>
            <RefreshCw size={14} aria-hidden="true" />
            {generating ? "Generating..." : summary ? "Refresh summary" : "Generate summary"}
          </button>
        )}
      </div>
      {error && (
        <div className="error-banner" role="alert">
          {error}
        </div>
      )}
      {loading ? (
        <p className="muted-note">Loading summary...</p>
      ) : !summary ? (
        <div className="empty-inline">
          <p>No summary yet.</p>
          {!canGenerate && <p className="muted-note">Only editors on this matter can generate one.</p>}
        </div>
      ) : (
        <div className="insight-summary">
          {summary.overview && <p className="lead-text">{summary.overview}</p>}
          <div className="insight-grid">
            <div className="insight-field">
              <h3 className="field-label">Parties</h3>
              <ul>
                {summary.parties.map((p) => (
                  <li key={p.name}>
                    <strong>{p.name}</strong>
                    {p.role ? ` — ${p.role}` : ""}
                  </li>
                ))}
                {summary.parties.length === 0 && <li>Not stated in the document.</li>}
              </ul>
            </div>
            <Section label="Term" section={summary.term} />
            <Section label="Payment" section={summary.payment} />
            <Section label="Termination" section={summary.termination} />
          </div>
          <div className="insight-field">
            <h3 className="field-label">Key obligations</h3>
            <ul>
              {summary.key_obligations.map((o, i) => (
                <li key={i}>
                  <strong>{o.party || "Party"}:</strong> {o.obligation} <Refs refs={o.clause_refs} />
                </li>
              ))}
              {summary.key_obligations.length === 0 && <li>Not stated in the document.</li>}
            </ul>
          </div>
          <div className="insight-field">
            <h3 className="field-label">
              Main risks{" "}
              <span className="field-hint">
                {summary.risks_source === "review_findings"
                  ? "from the review findings"
                  : "AI-identified and not yet reviewed. Run a review for a full check."}
              </span>
            </h3>
            <ul className="risk-list">
              {(showAllRisks ? summary.risks : summary.risks.slice(0, TOP_RISKS)).map((r, i) => (
                <li key={i}>
                  <div className="risk-line">
                    <span className={`severity-tag severity-${r.severity}`}>{r.severity}</span>
                    <strong>{r.risk}</strong>
                    <Refs refs={r.clause_refs} />
                  </div>
                  {r.detail && <p className="insight-detail">{r.detail}</p>}
                </li>
              ))}
              {summary.risks.length === 0 && <li>No risks identified.</li>}
            </ul>
            {summary.risks.length > TOP_RISKS && (
              <button type="button" className="link-btn" aria-expanded={showAllRisks} onClick={() => setShowAllRisks((v) => !v)}>
                {showAllRisks ? "Show fewer" : `Show all ${summary.risks.length} risks`}
              </button>
            )}
          </div>
          <p className="muted-note">{summary.disclaimer}</p>
        </div>
      )}
    </section>
  );
}

export function DocumentAskPanel({ token, matterId, doc }: { token: string; matterId: number; doc: MatterDocument }) {
  const [question, setQuestion] = useState("");
  const [lawMode, setLawMode] = useState<LawMode>("auto");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<DocumentAnswer | null>(null);
  const [error, setError] = useState("");

  async function handleAsk(e: FormEvent) {
    e.preventDefault();
    if (question.trim().length < 3) return;
    setAsking(true);
    setError("");
    try {
      setAnswer(await askDocument(matterId, doc.id, question.trim(), lawMode, token));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Question failed");
    } finally {
      setAsking(false);
    }
  }

  return (
    <section className="panel-card" aria-labelledby="ask-heading">
      <div className="panel-head">
        <div>
          <h2 id="ask-heading">Ask this document</h2>
          <p className="muted-note">
            Answers come only from this document and quote the clauses they rely on. If a quote or its support
            can't be verified, the answer is withheld.
          </p>
        </div>
      </div>
      <form className="ask-form" onSubmit={(e) => void handleAsk(e)}>
        <label className="field">
          <span>Your question</span>
          <input
            placeholder="e.g. How can either party terminate this agreement?"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={asking}
          />
        </label>
        <label className="field">
          <span>Statute lookup</span>
          <select value={lawMode} onChange={(e) => setLawMode(e.target.value as LawMode)} disabled={asking}>
            <option value="auto">Only if the question needs the law</option>
            <option value="off">This document only</option>
            <option value="on">Always include statutes</option>
          </select>
        </label>
        <button className="submit-button" type="submit" disabled={asking || question.trim().length < 3}>
          {asking ? "Checking..." : "Ask"}
        </button>
      </form>
      {error && (
        <div className="error-banner" role="alert">
          {error}
        </div>
      )}

      <div aria-live="polite">
        {answer && (
          <div className={`insight-answer ${answer.answer_status}`}>
            <div className="finding-top">
              <span className={`perm-badge ${answer.answer_status === "withheld" ? "perm-warn" : ""}`}>
                {answer.answer_status === "grounded" ? (
                  <>
                    <ShieldCheck size={12} aria-hidden="true" /> Grounded · quotes verified
                  </>
                ) : (
                  <>
                    <ShieldAlert size={12} aria-hidden="true" /> Withheld
                  </>
                )}
              </span>
              <span className="muted-note">
                {answer.law_consulted ? "Document and statute corpus" : "Document only"} · searched{" "}
                {answer.retrieved_passages.map((p) => p.clause_id).join(", ")}
              </span>
            </div>
            <p className="lead-text">{answer.answer}</p>
            {answer.document_citations.length > 0 && (
              <div className="insight-quotes">
                <h3 className="field-label">From this document</h3>
                {answer.document_citations.map((c, i) => (
                  <blockquote key={`${c.id}-${i}`}>
                    “{c.quote}”
                    <cite>
                      {c.label}
                      {c.page_start ? ` · p.${c.page_start}` : ""}
                    </cite>
                  </blockquote>
                ))}
              </div>
            )}
            {answer.law_citations.length > 0 && (
              <div className="insight-quotes law">
                <h3 className="field-label">
                  <BookOpen size={12} aria-hidden="true" /> From the statute corpus (not the document)
                </h3>
                {answer.law_citations.map((c, i) => (
                  <blockquote key={`${c.id}-${i}`}>
                    “{c.quote}”
                    <cite>
                      {c.act} {c.year} s.{c.section}
                      {c.title ? ` — ${c.title}` : ""}
                    </cite>
                  </blockquote>
                ))}
              </div>
            )}
            {answer.limitation && <p className="muted-note">Limitation: {answer.limitation}</p>}
          </div>
        )}
      </div>
    </section>
  );
}
