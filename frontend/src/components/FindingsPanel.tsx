import { useMemo, useState, type CSSProperties } from "react";
import { Check, Pencil, Sparkles, X } from "lucide-react";
import type { Finding, MatterDocument, RedlineResult } from "../api";
import { href } from "../router";

export const VALIDATION_LABEL: Record<string, string> = {
  verified: "Citations verified",
  needs_review: "Needs review",
  commercial_risk: "No statute established",
  rule_based: "Rule-based gap",
  disputed: "Disputed",
  unchecked: "Not checked",
  needs_human_review: "Needs human review",
};

const WITHHELD_NOTE =
  "Redraft withheld: the critic still found the issue after 2 retries. A lawyer should draft this clause.";

const SEVERITY_ORDER: Record<string, number> = { critical: 0, high: 1, medium: 2, low: 3 };
const STATUS_ORDER: Record<string, number> = { pending: 0, edited: 1, accepted: 2, rejected: 3 };

type Props = {
  findings: Finding[];
  docs: MatterDocument[];
  matterId: number;
  fixedDocId?: number;
  canAct: boolean;
  redlines: Record<number, RedlineResult>;
  redliningId: number | null;
  onReview: (findingId: number, decision: "accepted" | "rejected" | "edited", fix?: string) => Promise<void>;
  onRedline: (f: Finding) => Promise<void>;
};

export function FindingsPanel({
  findings,
  docs,
  matterId,
  fixedDocId,
  canAct,
  redlines,
  redliningId,
  onReview,
  onRedline,
}: Props) {
  const [docFilter, setDocFilter] = useState<string>("all");
  const [severity, setSeverity] = useState("all");
  const [status, setStatus] = useState("all");
  const [check, setCheck] = useState("all");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editedFix, setEditedFix] = useState("");

  const scoped = fixedDocId ? findings.filter((f) => f.document_id === fixedDocId) : findings;
  const visible = useMemo(
    () =>
      scoped
        .filter((f) => fixedDocId || docFilter === "all" || String(f.document_id) === docFilter)
        .filter((f) => severity === "all" || f.severity === severity)
        .filter((f) => status === "all" || f.status === status)
        .filter((f) => check === "all" || f.validation_status === check)
        .sort(
          (a, b) =>
            (SEVERITY_ORDER[a.severity] ?? 4) - (SEVERITY_ORDER[b.severity] ?? 4) ||
            (STATUS_ORDER[a.status] ?? 4) - (STATUS_ORDER[b.status] ?? 4),
        ),
    [scoped, fixedDocId, docFilter, severity, status, check],
  );
  const filtered = severity !== "all" || status !== "all" || check !== "all" || docFilter !== "all";
  const pending = scoped.filter((f) => f.status === "pending").length;

  const groups = fixedDocId
    ? [{ doc: docs.find((d) => d.id === fixedDocId), items: visible }]
    : docs
        .map((doc) => ({ doc, items: visible.filter((f) => f.document_id === doc.id) }))
        .filter((g) => g.items.length > 0);

  const options = (values: string[]) => Array.from(new Set(values)).filter(Boolean).sort();
  const capitalize = (v: string) => v.charAt(0).toUpperCase() + v.slice(1);

  if (scoped.length === 0) {
    return <p className="empty-inline">No findings yet. Run a review on a document to generate them.</p>;
  }

  return (
    <div className="findings-panel">
      <div className="filter-bar" role="group" aria-label="Filter findings">
        {!fixedDocId && (
          <label className="field compact">
            <span>Document</span>
            <select value={docFilter} onChange={(e) => setDocFilter(e.target.value)}>
              <option value="all">All documents</option>
              {docs.map((d) => (
                <option key={d.id} value={String(d.id)}>
                  {d.title} (v{d.version})
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="field compact">
          <span>Severity</span>
          <select value={severity} onChange={(e) => setSeverity(e.target.value)}>
            <option value="all">Any severity</option>
            {options(scoped.map((f) => f.severity)).map((v) => (
              <option key={v} value={v}>
                {capitalize(v)}
              </option>
            ))}
          </select>
        </label>
        <label className="field compact">
          <span>Decision</span>
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="all">Any decision</option>
            {options(scoped.map((f) => f.status)).map((v) => (
              <option key={v} value={v}>
                {capitalize(v)}
              </option>
            ))}
          </select>
        </label>
        <label className="field compact">
          <span>AI check</span>
          <select value={check} onChange={(e) => setCheck(e.target.value)}>
            <option value="all">Any result</option>
            {options(scoped.map((f) => f.validation_status)).map((v) => (
              <option key={v} value={v}>
                {VALIDATION_LABEL[v] || v}
              </option>
            ))}
          </select>
        </label>
        {filtered && (
          <button
            type="button"
            className="ghost-btn"
            onClick={() => {
              setDocFilter("all");
              setSeverity("all");
              setStatus("all");
              setCheck("all");
            }}
          >
            Clear filters
          </button>
        )}
      </div>
      <div className="decision-progress">
        <p className="muted-note" aria-live="polite">
          Showing {visible.length} of {scoped.length} finding(s) · {pending} awaiting a decision
        </p>
        <div
          className="progress-bar"
          role="progressbar"
          aria-label="Findings decided"
          aria-valuemin={0}
          aria-valuemax={scoped.length}
          aria-valuenow={scoped.length - pending}
        >
          <span style={{ width: `${((scoped.length - pending) / scoped.length) * 100}%` }} />
        </div>
      </div>

      {groups.map(({ doc, items }) => (
        <section key={doc?.id ?? "unknown"} className="finding-group" aria-label={doc ? `Findings for ${doc.title}` : "Findings"}>
          {!fixedDocId && doc && (
            <h3 className="group-heading">
              <a href={href({ name: "document", matterId, docId: doc.id, tab: "review" })}>
                {doc.title} <span className="mono-badge">v{doc.version}</span>
              </a>
              <span className="muted-note">{items.length} finding(s)</span>
            </h3>
          )}
          <ul className="finding-list">
            {items.map((f, i) => {
              const canRedline = f.validation_status === "verified";
              const humanReview = f.validation_status === "needs_human_review";
              const manual = redlines[f.id];
              const auto = manual ? null : f.redraft;
              return (
                <li
                  key={f.id}
                  className={`finding-card decision-${f.status} sev-${f.severity}`}
                  style={{ "--i": Math.min(i, 8) } as CSSProperties}
                >
                  <div className="finding-meta">
                    <span className={`severity-tag severity-${f.severity}`}>{f.severity}</span>
                    <span className="mono-badge">{f.clause_id || "Missing clause"}</span>
                    <span className="meta-text">{f.basis}</span>
                    <span className={`meta-text${humanReview ? " human-review" : ""}`}>
                      {VALIDATION_LABEL[f.validation_status] || "Not validated"}
                    </span>
                    <span className={`perm-badge status-${f.status}`}>{f.status}</span>
                  </div>
                  <h4 className="finding-title">{f.issue}</h4>
                  {f.explanation && <p className="finding-body">{f.explanation}</p>}
                  {f.suggested_fix && (
                    <p className="finding-fix">
                      <strong>Suggested fix:</strong> {f.suggested_fix}
                    </p>
                  )}
                  {f.citations?.length > 0 && (
                    <p className="muted-note">
                      Cited: {f.citations.map((c) => c.ref || `${c.act} s.${c.section}`).join(", ")}
                    </p>
                  )}

                  {editingId === f.id ? (
                    <div className="form-grid edit-fix">
                      <label className="field">
                        <span>Edited fix</span>
                        <textarea rows={3} value={editedFix} onChange={(e) => setEditedFix(e.target.value)} />
                      </label>
                      <div className="form-actions">
                        <button className="ghost-btn" onClick={() => setEditingId(null)}>
                          Cancel
                        </button>
                        <button
                          className="submit-button"
                          onClick={() => void onReview(f.id, "edited", editedFix).then(() => setEditingId(null))}
                        >
                          Save edited fix
                        </button>
                      </div>
                    </div>
                  ) : (
                    canAct && (
                      <div className="finding-actions">
                        <button
                          className="ghost-btn accept-btn"
                          aria-pressed={f.status === "accepted"}
                          onClick={() => void onReview(f.id, "accepted")}
                        >
                          <Check size={14} aria-hidden="true" /> Accept
                        </button>
                        <button
                          className="ghost-btn"
                          onClick={() => {
                            setEditingId(f.id);
                            setEditedFix(f.suggested_fix);
                          }}
                        >
                          <Pencil size={14} aria-hidden="true" /> Edit fix
                        </button>
                        <button
                          className="ghost-btn reject-btn"
                          aria-pressed={f.status === "rejected"}
                          onClick={() => void onReview(f.id, "rejected")}
                        >
                          <X size={14} aria-hidden="true" /> Reject
                        </button>
                        <button
                          className="ghost-btn"
                          disabled={redliningId === f.id || !canRedline}
                          aria-describedby={canRedline ? undefined : `redline-note-${f.id}`}
                          title={canRedline ? undefined : "Redline needs verified citations"}
                          onClick={() => void onRedline(f)}
                        >
                          <Sparkles size={14} aria-hidden="true" />
                          {redliningId === f.id ? "Drafting..." : "Draft redline"}
                        </button>
                        {!canRedline && (
                          <span id={`redline-note-${f.id}`} className="visually-hidden">
                            Redline needs verified citations
                          </span>
                        )}
                      </div>
                    )
                  )}

                  {manual && (
                    <div className={`redline-box${manual.proposed_clause ? "" : " withheld"}`}>
                      <div className="finding-top">
                        <span className="mono-badge">
                          {manual.proposed_clause ? manual.status : VALIDATION_LABEL.needs_human_review}
                        </span>
                        {manual.recheck_passed !== null && (
                          <span className="perm-badge">
                            Critic ({manual.recheck_rounds}x): {manual.recheck_passed ? "Resolved" : "Not resolved"}
                          </span>
                        )}
                      </div>
                      {manual.proposed_clause ? (
                        <>
                          <p className="finding-body">{manual.proposed_clause}</p>
                          <p className="muted-note">{manual.reason}</p>
                        </>
                      ) : (
                        <p className="muted-note">{WITHHELD_NOTE}</p>
                      )}
                    </div>
                  )}
                  {auto?.outcome === "needs_human_review" && (
                    <div className="redline-box withheld">
                      <p className="muted-note">{WITHHELD_NOTE}</p>
                    </div>
                  )}
                  {auto?.proposed_clause && (
                    <div className="redline-box">
                      <div className="finding-top">
                        <span className="mono-badge">DRAFT: for lawyer review</span>
                        {auto.outcome === "accepted" && (
                          <span className="perm-badge">Critic ({auto.critic_rounds}x): Resolved</span>
                        )}
                      </div>
                      <p className="finding-body">{auto.proposed_clause}</p>
                      {auto.reason && <p className="muted-note">{auto.reason}</p>}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          {items.length === 0 && <p className="empty-inline">No findings match these filters.</p>}
        </section>
      ))}
      {!fixedDocId && groups.length === 0 && <p className="empty-inline">No findings match these filters.</p>}
    </div>
  );
}
