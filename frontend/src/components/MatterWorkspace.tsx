import { useEffect, useState, type CSSProperties, type DragEvent, type FormEvent } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Download,
  FileText,
  FolderOpen,
  History,
  MessageSquare,
  Plus,
  RefreshCw,
  Send,
  Shield,
  Sparkles,
  Trash2,
  Upload,
  Users,
} from "lucide-react";
import {
  addMember,
  analyzeDocument,
  approveReport,
  createMatter,
  deleteDocument,
  deleteMatter,
  draftRedline,
  exportDraftDocx,
  generateDraft,
  getEsignStatus,
  getMatter,
  getMatterAudit,
  listDocuments,
  listDraftTemplates,
  listFindings,
  listMatters,
  listMembers,
  listReports,
  listSignatures,
  refreshSignature,
  reviewFinding,
  saveDraftToMatter,
  sendForSignature,
  uploadDocument,
  type AnalysisTask,
  type AuditEntry,
  type DraftResult,
  type DraftTemplate,
  type Finding,
  type Matter,
  type MatterDocument,
  type MatterMember,
  type RedlineResult,
  type Report,
  type SignatureEnvelope,
  type Signer,
  type User,
} from "../api";
import { href, MATTER_TABS, navigate, type MatterTab, type Route } from "../router";
import { DocumentPage } from "./DocumentPage";
import { FindingsPanel } from "./FindingsPanel";

type Props = {
  token: string;
  user: User;
  route: Exclude<Route, { name: "research" }>;
};

const TAB_META: Record<MatterTab, { label: string; icon: typeof FileText }> = {
  documents: { label: "Documents", icon: FileText },
  findings: { label: "Findings", icon: AlertTriangle },
  reports: { label: "Reports", icon: Shield },
  drafting: { label: "Drafting", icon: Sparkles },
  members: { label: "Members", icon: Users },
  audit: { label: "Audit", icon: History },
};

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

function Banner({ error, notice }: { error: string; notice: string }) {
  return (
    <>
      <div role="alert">{error && <div className="error-banner">{error}</div>}</div>
      <div role="status">
        {notice && (
          <div className="notice-banner">
            <CheckCircle2 size={16} aria-hidden="true" /> <span>{notice}</span>
          </div>
        )}
      </div>
    </>
  );
}

export function MatterWorkspace({ token, user, route }: Props) {
  const matterId = route.name === "matter" || route.name === "document" ? route.matterId : null;

  const [matters, setMatters] = useState<Matter[]>([]);
  const [matter, setMatter] = useState<Matter | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [title, setTitle] = useState("");
  const [reference, setReference] = useState("");
  const [clientName, setClientName] = useState("");
  const [description, setDescription] = useState("");

  const [docs, setDocs] = useState<MatterDocument[]>([]);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [reports, setReports] = useState<Report[]>([]);
  const [members, setMembers] = useState<MatterMember[]>([]);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [analyzingId, setAnalyzingId] = useState<number | null>(null);
  const [uploading, setUploading] = useState(false);
  const [dragActive, setDragActive] = useState(false);

  const [templates, setTemplates] = useState<DraftTemplate[]>([]);
  const [selectedTemplateId, setSelectedTemplateId] = useState("NDA-MUTUAL-01");
  const [draftSlots, setDraftSlots] = useState<Record<string, string>>({});
  const [draftPosition, setDraftPosition] = useState<"preferred" | "fallback">("preferred");
  const [draftResult, setDraftResult] = useState<DraftResult | null>(null);
  const [draftLoading, setDraftLoading] = useState(false);
  const [redlines, setRedlines] = useState<Record<number, RedlineResult>>({});
  const [redliningId, setRedliningId] = useState<number | null>(null);

  const [memberEmail, setMemberEmail] = useState("");
  const [memberPerm, setMemberPerm] = useState("viewer");
  const [reportDrafts, setReportDrafts] = useState<Record<number, string>>({});

  const [esignConfigured, setEsignConfigured] = useState(false);
  const [signatures, setSignatures] = useState<SignatureEnvelope[]>([]);
  const [signerForms, setSignerForms] = useState<Record<number, Signer[]>>({});
  const [sendingReportId, setSendingReportId] = useState<number | null>(null);
  const [refreshingSignatureId, setRefreshingSignatureId] = useState<number | null>(null);
  const [savingDraft, setSavingDraft] = useState(false);

  const canReview = user.role === "lawyer" || user.role === "admin";
  const canEdit = matter ? matter.permission !== "viewer" : false;

  async function refreshMatters() {
    setLoading(true);
    setError("");
    try {
      setMatters(await listMatters(token));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load matters");
    } finally {
      setLoading(false);
    }
  }

  async function loadMatterDetail(id: number) {
    setError("");
    try {
      const [m, d, f, r, mem, a, s, esign] = await Promise.all([
        getMatter(id, token),
        listDocuments(id, token),
        listFindings(id, token),
        listReports(id, token),
        listMembers(id, token),
        getMatterAudit(id, token),
        listSignatures(id, token),
        getEsignStatus(token)
          .then((st) => st.configured)
          .catch(() => false),
      ]);
      setMatter(m);
      setDocs(d);
      setFindings(f);
      setReports(r);
      setMembers(mem);
      setAudit(a);
      setSignatures(s);
      setEsignConfigured(esign);
      setReportDrafts(Object.fromEntries(r.map((rep) => [rep.id, rep.content_md])));
    } catch (e) {
      setMatter(null);
      setError(e instanceof Error ? e.message : "Failed to load matter details");
    }
  }

  useEffect(() => {
    void refreshMatters();
  }, [token]);

  useEffect(() => {
    setNotice("");
    if (matterId === null) {
      setMatter(null);
      return;
    }
    if (matter?.id !== matterId) {
      setMatter(null);
      setRedlines({});
      void loadMatterDetail(matterId);
    }
  }, [matterId, token]);

  useEffect(() => {
    const parts: string[] = [];
    if (route.name === "matters") parts.push("My matters");
    if (route.name === "new-matter") parts.push("New matter");
    if (route.name === "document") {
      const doc = docs.find((d) => d.id === route.docId);
      parts.push(doc?.title || "Document");
    }
    if (route.name === "matter") parts.push(route.tab.charAt(0).toUpperCase() + route.tab.slice(1));
    if (matterId !== null) parts.push(matter?.reference || "Matter");
    document.title = [...parts, "Nyaya"].join(" · ");
  }, [route, matter, docs, matterId]);

  useEffect(() => {
    if (route.name === "matter" && route.tab === "drafting" && templates.length === 0) {
      listDraftTemplates(token)
        .then((list) => {
          setTemplates(list);
          if (list.length > 0 && !list.some((t) => t.template_id === selectedTemplateId)) {
            setSelectedTemplateId(list[0].template_id);
          }
        })
        .catch((err) => setError(err instanceof Error ? err.message : "Failed to load drafting templates"));
    }
  }, [route, token]);

  async function handleCreateMatter(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const created = await createMatter({ title, reference, description, client_name: clientName }, token);
      setTitle("");
      setReference("");
      setClientName("");
      setDescription("");
      await refreshMatters();
      navigate({ name: "matter", matterId: created.id, tab: "documents" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create matter");
    }
  }

  async function handleUpload(fileList: FileList | null) {
    if (!matter || !fileList?.length) return;
    setError("");
    setNotice("");
    setUploading(true);
    try {
      const uploaded = await uploadDocument(matter.id, fileList[0], token);
      await loadMatterDetail(matter.id);
      setNotice(
        `Uploaded ${uploaded.filename} (v${uploaded.version}, ${uploaded.page_count} page(s), ${uploaded.clause_count} clause(s)).`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  async function handleAnalyze(doc: MatterDocument, task: AnalysisTask, party: string, redact: boolean) {
    if (!matter) return;
    setAnalyzingId(doc.id);
    setError("");
    setNotice("");
    try {
      const res = await analyzeDocument(doc.id, token, task, party, redact);
      await loadMatterDetail(matter.id);
      setNotice(`Review finished: ${res.findings.length} finding(s) and a draft report were created.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Analysis failed");
    } finally {
      setAnalyzingId(null);
    }
  }

  async function handleGenerateDraft(e: FormEvent) {
    e.preventDefault();
    setDraftLoading(true);
    setError("");
    try {
      setDraftResult(
        await generateDraft(
          { template_id: selectedTemplateId, slots: draftSlots, position: draftPosition, include_optional: [] },
          token,
        ),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Draft generation failed");
    } finally {
      setDraftLoading(false);
    }
  }

  async function handleDraftRedline(f: Finding) {
    setRedliningId(f.id);
    setError("");
    try {
      const res = await draftRedline(
        {
          finding_id: f.id,
          original_clause: f.explanation || f.issue,
          finding_issue: f.issue,
          suggested_fix: f.suggested_fix,
          clause_id: f.clause_id || "C1",
          clause_heading: f.clause_heading || "Clause",
          clause_type: f.finding_type || "",
          position: draftPosition,
        },
        token,
      );
      setRedlines((prev) => ({ ...prev, [f.id]: res }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Redline failed");
    } finally {
      setRedliningId(null);
    }
  }

  async function handleReview(findingId: number, decision: "accepted" | "rejected" | "edited", fixText?: string) {
    setError("");
    try {
      const updated = await reviewFinding(findingId, { decision, edited_fix: fixText }, token);
      setFindings((prev) => prev.map((f) => (f.id === updated.id ? updated : f)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Review failed");
    }
  }

  async function handleApproveReport(reportId: number) {
    if (!matter) return;
    setError("");
    try {
      await approveReport(reportId, { content_md: reportDrafts[reportId] }, token);
      await loadMatterDetail(matter.id);
      setNotice("Report approved and recorded in the audit trail.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval failed");
    }
  }

  async function handleSaveDraft() {
    if (!matter || !draftResult) return;
    const tpl = templates.find((t) => t.template_id === draftResult.template_id);
    setSavingDraft(true);
    setError("");
    try {
      await saveDraftToMatter(
        matter.id,
        { title: tpl?.title || draftResult.template_id, content_md: draftResult.draft_md },
        token,
      );
      await loadMatterDetail(matter.id);
      setNotice("Draft saved to Reports. A lawyer must approve it before it can be sent for signature.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save draft");
    } finally {
      setSavingDraft(false);
    }
  }

  function signersFor(reportId: number): Signer[] {
    return signerForms[reportId] || [{ name: "", email: "" }];
  }

  function updateSigner(reportId: number, index: number, field: keyof Signer, value: string) {
    setSignerForms((prev) => {
      const current = prev[reportId] || [{ name: "", email: "" }];
      return { ...prev, [reportId]: current.map((s, i) => (i === index ? { ...s, [field]: value } : s)) };
    });
  }

  async function handleSendForSignature(e: FormEvent, reportId: number) {
    e.preventDefault();
    if (!matter) return;
    setSendingReportId(reportId);
    setError("");
    try {
      const sent = await sendForSignature(reportId, signersFor(reportId), token);
      setSignerForms((prev) => ({ ...prev, [reportId]: [{ name: "", email: "" }] }));
      await loadMatterDetail(matter.id);
      setNotice(`Sent for e-signature (DocuSign envelope ${sent.envelope_id}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send for signature");
    } finally {
      setSendingReportId(null);
    }
  }

  async function handleRefreshSignature(signatureId: number) {
    setRefreshingSignatureId(signatureId);
    setError("");
    try {
      const updated = await refreshSignature(signatureId, token);
      setSignatures((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not refresh signature status");
    } finally {
      setRefreshingSignatureId(null);
    }
  }

  async function handleAddMember(e: FormEvent) {
    e.preventDefault();
    if (!matter) return;
    setError("");
    try {
      await addMember(matter.id, { user_email: memberEmail, permission: memberPerm }, token);
      setMemberEmail("");
      await loadMatterDetail(matter.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add member");
    }
  }

  async function handleDeleteMatter(m: Matter) {
    if (!window.confirm(`Delete matter "${m.title}" (${m.reference}) and all its documents and findings?`)) return;
    setError("");
    try {
      await deleteMatter(m.id, token);
      setMatters((prev) => prev.filter((item) => item.id !== m.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete matter");
    }
  }

  async function handleDeleteDocument(d: MatterDocument) {
    if (!matter) return;
    if (!window.confirm(`Delete document "${d.title}" (v${d.version}) and its findings?`)) return;
    setError("");
    try {
      await deleteDocument(d.id, token);
      navigate({ name: "matter", matterId: matter.id, tab: "documents" });
      await loadMatterDetail(matter.id);
      setNotice(`Deleted ${d.filename}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete document");
    }
  }

  // ---------------------------------------------------------------- matters list
  if (route.name === "matters") {
    return (
      <section className="workspace-wrap">
        <header className="page-header">
          <div>
            <p className="page-kicker">
              {greeting()}, {user.name.split(" ")[0]}
            </p>
            <h1 id="page-heading" tabIndex={-1}>
              My matters
            </h1>
          </div>
          {canReview && (
            <a className="submit-button" href={href({ name: "new-matter" })}>
              <Plus size={15} aria-hidden="true" /> New matter
            </a>
          )}
        </header>
        <Banner error={error} notice={notice} />
        {loading ? (
          <p className="muted-note">Loading matters...</p>
        ) : matters.length === 0 ? (
          <div className="panel-card empty-box">
            <FolderOpen size={22} aria-hidden="true" />
            <p>No matters assigned to {user.name} yet.</p>
          </div>
        ) : (
          <ul className="matter-grid">
            {matters.map((m, i) => (
              <li key={m.id} className="matter-card" style={{ "--i": i } as CSSProperties}>
                <div className="matter-card-top">
                  <span className="mono-badge">{m.reference}</span>
                  <div className="row-actions">
                    <span className="perm-badge">{m.permission}</span>
                    {(m.permission === "owner" || user.role === "admin") && (
                      <button
                        type="button"
                        className="icon-btn"
                        aria-label={`Delete matter ${m.title}`}
                        onClick={() => void handleDeleteMatter(m)}
                      >
                        <Trash2 size={15} aria-hidden="true" />
                      </button>
                    )}
                  </div>
                </div>
                <h2>
                  <a className="card-link" href={href({ name: "matter", matterId: m.id, tab: "documents" })}>
                    {m.title}
                  </a>
                </h2>
                <p>{m.description || "No description provided."}</p>
                <div className="matter-card-foot">
                  <span>
                    {m.client_name || "Internal"} · {m.jurisdiction}
                  </span>
                  <span className="open-cue" aria-hidden="true">
                    Open <ArrowRight size={14} />
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    );
  }

  // ---------------------------------------------------------------- new matter
  if (route.name === "new-matter") {
    return (
      <section className="workspace-wrap narrow">
        <nav className="breadcrumb-trail" aria-label="Breadcrumb">
          <a href={href({ name: "matters" })}>Matters</a>
          <span aria-hidden="true">/</span>
          <span aria-current="page">New matter</span>
        </nav>
        <header className="page-header">
          <h1 id="page-heading" tabIndex={-1}>
            New matter
          </h1>
        </header>
        <Banner error={error} notice={notice} />
        {!canReview ? (
          <p className="muted-note">Only lawyers and admins can create matters.</p>
        ) : (
          <form className="panel-card form-grid" onSubmit={handleCreateMatter}>
            <div className="two-col">
              <label className="field">
                <span>Matter title</span>
                <input
                  placeholder="e.g. Acme Services Agreement"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  required
                />
              </label>
              <label className="field">
                <span>Reference</span>
                <input
                  placeholder="e.g. MTR-2026-009"
                  value={reference}
                  onChange={(e) => setReference(e.target.value)}
                  required
                />
              </label>
            </div>
            <label className="field">
              <span>Client name (optional)</span>
              <input value={clientName} onChange={(e) => setClientName(e.target.value)} />
            </label>
            <label className="field">
              <span>Description (optional)</span>
              <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={3} />
            </label>
            <div className="form-actions">
              <a className="ghost-btn" href={href({ name: "matters" })}>
                Cancel
              </a>
              <button className="submit-button" type="submit">
                Create matter
              </button>
            </div>
          </form>
        )}
      </section>
    );
  }

  // ---------------------------------------------------------------- matter + document
  if (!matter) {
    return (
      <section className="workspace-wrap">
        <Banner error={error} notice="" />
        {!error && <p className="muted-note">Loading matter...</p>}
        <a className="ghost-btn" href={href({ name: "matters" })}>
          Back to matters
        </a>
      </section>
    );
  }

  if (route.name === "document") {
    const doc = docs.find((d) => d.id === route.docId);
    if (!doc) {
      return (
        <section className="workspace-wrap">
          <p className="error-banner" role="alert">
            This document is not in {matter.reference}. It may have been deleted.
          </p>
          <a className="ghost-btn" href={href({ name: "matter", matterId: matter.id, tab: "documents" })}>
            Back to documents
          </a>
        </section>
      );
    }
    return (
      <>
        <Banner error={error} notice={notice} />
        <DocumentPage
          token={token}
          matter={matter}
          doc={doc}
          tab={route.tab}
          findings={findings}
          docs={docs}
          reports={reports}
          canEdit={canEdit}
          canReview={canReview}
          analyzing={analyzingId === doc.id}
          redlines={redlines}
          redliningId={redliningId}
          onAnalyze={handleAnalyze}
          onDelete={handleDeleteDocument}
          onReview={handleReview}
          onRedline={handleDraftRedline}
        />
      </>
    );
  }

  const tab = route.tab;
  const counts: Partial<Record<MatterTab, number>> = {
    documents: docs.length,
    findings: findings.filter((f) => f.status === "pending").length,
    reports: reports.length,
    members: members.length,
  };
  const docTitle = (id: number | null) => docs.find((d) => d.id === id)?.title;
  const uploadInput = (
    <input
      type="file"
      accept=".pdf,.docx,.txt"
      className="visually-hidden"
      disabled={uploading}
      onChange={(e) => {
        void handleUpload(e.target.files);
        e.target.value = "";
      }}
    />
  );
  const dropHandlers = canEdit
    ? {
        onDragOver: (e: DragEvent) => {
          e.preventDefault();
          setDragActive(true);
        },
        onDragLeave: (e: DragEvent) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragActive(false);
        },
        onDrop: (e: DragEvent) => {
          e.preventDefault();
          setDragActive(false);
          if (!uploading) void handleUpload(e.dataTransfer.files);
        },
      }
    : {};

  return (
    <section className="workspace-wrap">
      <nav className="breadcrumb-trail" aria-label="Breadcrumb">
        <a href={href({ name: "matters" })}>Matters</a>
        <span aria-hidden="true">/</span>
        <span aria-current="page">{matter.reference}</span>
      </nav>
      <header className="page-header">
        <div>
          <h1 id="page-heading" tabIndex={-1}>
            {matter.title}
          </h1>
          <p className="page-meta">
            {matter.client_name || "Internal"} · {matter.jurisdiction} · your access: {matter.permission}
          </p>
        </div>
      </header>

      <nav className="section-tabs" aria-label="Matter sections">
        {MATTER_TABS.map((t) => {
          const Icon = TAB_META[t].icon;
          return (
            <a key={t} href={href({ name: "matter", matterId: matter.id, tab: t })} aria-current={tab === t ? "page" : undefined}>
              <Icon size={15} aria-hidden="true" /> {TAB_META[t].label}
              {counts[t] ? (
                <span className="count-pill" aria-label={t === "findings" ? `${counts[t]} pending` : undefined}>
                  {counts[t]}
                </span>
              ) : null}
            </a>
          );
        })}
      </nav>

      <Banner error={error} notice={notice} />

      {tab === "documents" && (
        <div className={`stack drop-area ${dragActive ? "is-drag" : ""}`} {...dropHandlers}>
          {docs.length > 0 && canEdit && (
            <div className="section-toolbar">
              <span className="muted-note">Drag a file onto this list, or</span>
              <label className={`submit-button ${uploading ? "is-busy" : ""}`}>
                <Upload size={15} aria-hidden="true" /> {uploading ? "Uploading..." : "Upload document"}
                {uploadInput}
              </label>
            </div>
          )}
          {docs.length === 0 ? (
            canEdit ? (
              <label className={`upload-box ${uploading ? "is-busy" : ""} ${dragActive ? "is-drag" : ""}`}>
                <span className="upload-icon" aria-hidden="true">
                  <Upload size={20} />
                </span>
                <span className="upload-copy">
                  <strong>{uploading ? "Uploading and parsing..." : "Drag a contract here or click to browse"}</strong>
                  <small>PDF, DOCX or TXT.</small>
                </span>
                {uploadInput}
              </label>
            ) : (
              <p className="empty-inline">No documents uploaded yet.</p>
            )
          ) : (
            <table className="data-table">
              <caption className="visually-hidden">Documents in {matter.reference}</caption>
              <thead>
                <tr>
                  <th scope="col">Document</th>
                  <th scope="col">Status</th>
                  <th scope="col">Pages / clauses</th>
                  <th scope="col">Findings</th>
                  <th scope="col">Uploaded</th>
                  <th scope="col"><span className="visually-hidden">Open</span></th>
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => {
                  const docFindings = findings.filter((f) => f.document_id === d.id);
                  const pending = docFindings.filter((f) => f.status === "pending").length;
                  return (
                    <tr key={d.id}>
                      <td data-label="Document">
                        <a className="table-link" href={href({ name: "document", matterId: matter.id, docId: d.id, tab: "summary" })}>
                          <FileText size={15} aria-hidden="true" /> {d.title}
                        </a>{" "}
                        <span className="mono-badge">v{d.version}</span>
                      </td>
                      <td data-label="Status">
                        <span className={`status-pill status-${d.status}`}>{d.status.replace("_", " ")}</span>
                      </td>
                      <td data-label="Pages / clauses">
                        {d.page_count} / {d.clause_count}
                      </td>
                      <td data-label="Findings">
                        {docFindings.length ? (
                          <a href={href({ name: "document", matterId: matter.id, docId: d.id, tab: "review" })}>
                            {docFindings.length} ({pending} pending)
                          </a>
                        ) : (
                          <span className="muted-note">Not reviewed</span>
                        )}
                      </td>
                      <td data-label="Uploaded">{new Date(d.created_at).toLocaleDateString()}</td>
                      <td data-label="Open">
                        <span className="row-actions">
                          <a className="ghost-btn" href={href({ name: "document", matterId: matter.id, docId: d.id, tab: "summary" })} aria-label={`Summary of ${d.title}`}>
                            <FileText size={14} aria-hidden="true" /> Summary
                          </a>
                          <a className="ghost-btn" href={href({ name: "document", matterId: matter.id, docId: d.id, tab: "ask" })} aria-label={`Ask a question about ${d.title}`}>
                            <MessageSquare size={14} aria-hidden="true" /> Ask
                          </a>
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      )}

      {tab === "findings" && (
        <FindingsPanel
          findings={findings}
          docs={docs}
          matterId={matter.id}
          canAct={canReview && canEdit}
          redlines={redlines}
          redliningId={redliningId}
          onReview={handleReview}
          onRedline={handleDraftRedline}
        />
      )}

      {tab === "reports" && (
        <div className="stack">
          {reports.length === 0 && <p className="empty-inline">No reports yet. Run a review or save a draft.</p>}
          {reports.map((r, index) => (
            <details key={r.id} className="panel-card report-card" open={index === 0}>
              <summary>
                <span className="report-title">
                  {r.title} <span className="mono-badge">v{r.version}</span>
                </span>
                <span className="report-meta">
                  {r.kind === "draft" ? "Generated draft" : docTitle(r.document_id) || "Review report"} ·{" "}
                  {new Date(r.created_at).toLocaleDateString()}
                </span>
                <span className={`status-pill status-${r.status}`}>{r.status}</span>
              </summary>
              <label className="field">
                <span className="visually-hidden">Report text</span>
                <textarea
                  className="report-editor"
                  rows={12}
                  value={reportDrafts[r.id] ?? r.content_md}
                  disabled={r.status === "approved" || !canReview}
                  onChange={(e) => setReportDrafts((prev) => ({ ...prev, [r.id]: e.target.value }))}
                />
              </label>
              {canReview && canEdit && r.status !== "approved" && (
                <div className="form-actions">
                  <button className="submit-button" onClick={() => void handleApproveReport(r.id)}>
                    <CheckCircle2 size={15} aria-hidden="true" /> Approve report
                  </button>
                </div>
              )}
              {r.kind === "draft" && r.status === "approved" && (
                <div className="subpanel">
                  <h3>
                    <Send size={15} aria-hidden="true" /> E-signature
                  </h3>
                  {!esignConfigured ? (
                    <p className="muted-note">
                      E-signature is not configured. An administrator must set the DOCUSIGN_* environment variables on
                      the API server.
                    </p>
                  ) : (
                    canEdit && (
                      <form className="form-grid" onSubmit={(e) => void handleSendForSignature(e, r.id)}>
                        {signersFor(r.id).map((s, i) => (
                          <div key={i} className="two-col">
                            <label className="field">
                              <span>Signer {i + 1} name</span>
                              <input value={s.name} onChange={(e) => updateSigner(r.id, i, "name", e.target.value)} required />
                            </label>
                            <label className="field">
                              <span>Signer {i + 1} email</span>
                              <input
                                type="email"
                                value={s.email}
                                onChange={(e) => updateSigner(r.id, i, "email", e.target.value)}
                                required
                              />
                            </label>
                          </div>
                        ))}
                        <div className="form-actions">
                          <button
                            type="button"
                            className="ghost-btn"
                            onClick={() =>
                              setSignerForms((prev) => ({ ...prev, [r.id]: [...signersFor(r.id), { name: "", email: "" }] }))
                            }
                          >
                            <Plus size={14} aria-hidden="true" /> Add signer
                          </button>
                          <button className="submit-button" type="submit" disabled={sendingReportId === r.id}>
                            <Send size={14} aria-hidden="true" />{" "}
                            {sendingReportId === r.id ? "Sending..." : "Send for signature"}
                          </button>
                        </div>
                      </form>
                    )
                  )}
                  {signatures
                    .filter((s) => s.report_id === r.id)
                    .map((s) => (
                      <div key={s.id} className="item-row">
                        <div>
                          <strong>
                            Envelope <span className="mono-badge">{s.envelope_id}</span>
                          </strong>
                          <p className="muted-note">
                            {s.signers.map((sg) => `${sg.name} <${sg.email}>`).join(", ")} · sent{" "}
                            {new Date(s.sent_at).toLocaleString()}
                            {s.completed_at && ` · completed ${new Date(s.completed_at).toLocaleString()}`}
                          </p>
                        </div>
                        <div className="row-actions">
                          <span className="perm-badge">{s.status}</span>
                          {esignConfigured && (
                            <button
                              type="button"
                              className="ghost-btn"
                              disabled={refreshingSignatureId === s.id}
                              onClick={() => void handleRefreshSignature(s.id)}
                            >
                              <RefreshCw size={14} aria-hidden="true" />{" "}
                              {refreshingSignatureId === s.id ? "Refreshing..." : "Refresh"}
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                </div>
              )}
            </details>
          ))}
        </div>
      )}

      {tab === "members" && (
        <div className="stack">
          {matter.permission === "owner" && (
            <form className="panel-card inline-form" onSubmit={handleAddMember}>
              <label className="field">
                <span>Collaborator email</span>
                <input
                  type="email"
                  placeholder="e.g. lawyer_b@nyaya.local"
                  value={memberEmail}
                  onChange={(e) => setMemberEmail(e.target.value)}
                  required
                />
              </label>
              <label className="field">
                <span>Access</span>
                <select value={memberPerm} onChange={(e) => setMemberPerm(e.target.value)}>
                  <option value="viewer">Viewer</option>
                  <option value="editor">Editor</option>
                  <option value="owner">Owner</option>
                </select>
              </label>
              <button className="submit-button" type="submit">
                Add member
              </button>
            </form>
          )}
          <table className="data-table">
            <caption className="visually-hidden">Members of {matter.reference}</caption>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Email</th>
                <th scope="col">Role</th>
                <th scope="col">Access</th>
              </tr>
            </thead>
            <tbody>
              {members.map((m) => (
                <tr key={m.user_id}>
                  <td data-label="Name">{m.name}</td>
                  <td data-label="Email">{m.email}</td>
                  <td data-label="Role">{m.role}</td>
                  <td data-label="Access">
                    <span className="perm-badge">{m.permission}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "drafting" && (
        <div className="stack">
          <form className="panel-card form-grid" onSubmit={(e) => void handleGenerateDraft(e)}>
            <div className="panel-head">
              <div>
                <h2>Template drafting</h2>
                <p className="muted-note">
                  Missing facts stay marked as [●] placeholders. Every draft needs lawyer approval.
                </p>
              </div>
            </div>
            <div className="form-row">
              <label className="field">
                <span>Template</span>
                <select
                  value={selectedTemplateId}
                  onChange={(e) => {
                    setSelectedTemplateId(e.target.value);
                    setDraftSlots({});
                  }}
                >
                  {templates.map((t) => (
                    <option key={t.template_id} value={t.template_id}>
                      {t.title} (v{t.version})
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Negotiating position</span>
                <select
                  value={draftPosition}
                  onChange={(e) => setDraftPosition(e.target.value as "preferred" | "fallback")}
                >
                  <option value="preferred">Preferred position</option>
                  <option value="fallback">Fallback position</option>
                </select>
              </label>
            </div>
            <div className="two-col">
              {(templates.find((t) => t.template_id === selectedTemplateId)?.slots || []).map((slot) => (
                <label className="field" key={slot}>
                  <span>{slot.replace(/_/g, " ")}</span>
                  <input
                    type="text"
                    value={draftSlots[slot] || ""}
                    onChange={(e) => setDraftSlots((prev) => ({ ...prev, [slot]: e.target.value }))}
                  />
                </label>
              ))}
            </div>
            <div className="form-actions">
              <button className="submit-button" type="submit" disabled={draftLoading}>
                <Sparkles size={14} aria-hidden="true" /> {draftLoading ? "Generating..." : "Generate draft"}
              </button>
            </div>
          </form>

          {draftResult && (
            <section className="panel-card" aria-label="Generated draft">
              <div className="finding-top">
                <span className="mono-badge">
                  {draftResult.template_id} v{draftResult.template_version} · {draftResult.position}
                </span>
                <div className="row-actions">
                  <span className="perm-badge">
                    {draftResult.consistency_passed
                      ? "All slots filled"
                      : `${draftResult.unfilled_slots.length} unfilled [●] slot(s)`}
                  </span>
                  <button
                    type="button"
                    className="ghost-btn"
                    onClick={() => void exportDraftDocx(draftResult.template_id, draftResult.draft_md, token)}
                  >
                    <Download size={14} aria-hidden="true" /> Download DOCX
                  </button>
                  {canEdit && (
                    <button type="button" className="ghost-btn" disabled={savingDraft} onClick={() => void handleSaveDraft()}>
                      <Send size={14} aria-hidden="true" /> {savingDraft ? "Saving..." : "Save for approval"}
                    </button>
                  )}
                </div>
              </div>
              <pre className="report-pre">{draftResult.draft_md}</pre>
            </section>
          )}
        </div>
      )}

      {tab === "audit" && (
        <table className="data-table">
          <caption className="visually-hidden">Audit trail for {matter.reference}</caption>
          <thead>
            <tr>
              <th scope="col">When</th>
              <th scope="col">Action</th>
              <th scope="col">Resource</th>
              <th scope="col">Outcome</th>
              <th scope="col">User</th>
            </tr>
          </thead>
          <tbody>
            {audit.map((a) => (
              <tr key={a.id}>
                <td data-label="When">{new Date(a.created_at).toLocaleString()}</td>
                <td data-label="Action">{a.action}</td>
                <td data-label="Resource">
                  {a.resource_type} #{a.resource_id}
                </td>
                <td data-label="Outcome">
                  <span className={`status-pill status-${a.outcome}`}>{a.outcome}</span>
                </td>
                <td data-label="User">#{a.user_id ?? "system"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
