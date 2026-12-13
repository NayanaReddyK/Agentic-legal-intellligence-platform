import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  ArrowLeft, ArrowRight, BookOpen, Briefcase, ChevronDown,
  CircleHelp, Clock3, ExternalLink, LogOut, Menu, Plus,
  Scale, Search, ShieldCheck, Sparkles, X,
} from "lucide-react";
import { API, login, logout, type User } from "./api";
import { MatterWorkspace } from "./components/MatterWorkspace";
import { href, navigate, useRoute } from "./router";

const HISTORY_PREVIEW = 5;

type Citation = {
  id: string; act: string; year?: string | number | null; section: string;
  title: string; text: string; source_url?: string; mirror_url?: string;
  source_publisher?: string; distance?: number | null;
  source_warning?: string;
  quoted_passage?: string; quote_verified?: boolean;
};
type ResearchResult = {
  research_id?: number;
  question: string; answer: string; limitation: string; citations: Citation[];
  abstained: boolean; retrieved_count: number; workflow: WorkflowStep[];
  answer_status?: "grounded" | "withheld"; withheld_reason?: string;
  feedback?: string;
};
type WorkflowStep = { name: string; status: string; detail: string };
type Corpus = {
  indexed_records: number; instruments: string[]; historical_records?: number;
  historical_collection_note?: string;
};
const examples = [
  "What duties does the Companies Act place on directors?",
  "When is an audit committee required for a company?",
  "What must a company file to register its office?",
];

function App() {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem("nyaya_token"));
  const [refreshToken, setRefreshToken] = useState<string | null>(() => localStorage.getItem("nyaya_refresh"));
  const [user, setUser] = useState<User | null>(() => {
    const raw = localStorage.getItem("nyaya_user");
    return raw ? (JSON.parse(raw) as User) : null;
  });
  const route = useRoute();
  const view = route.name === "research" ? "research" : "matters";
  const mainRef = useRef<HTMLElement>(null);
  const lastRouteHref = useRef(href(route));
  const [historyExpanded, setHistoryExpanded] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(view === "research");
  useEffect(() => setHistoryOpen(view === "research"), [view]);
  const [helpOpen, setHelpOpen] = useState(false);

  // Login form state
  const [email, setEmail] = useState("lawyer_a@nyaya.local");
  const [password, setPassword] = useState("LawyerAPass123!");
  const [authError, setAuthError] = useState("");
  const [authLoading, setAuthLoading] = useState(false);

  // Legal research state
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<ResearchResult | null>(null);
  const [corpus, setCorpus] = useState<Corpus | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [openSource, setOpenSource] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [historyItems, setHistoryItems] = useState<ResearchResult[]>([]);

  useEffect(() => {
    fetch(`${API}/api/corpus`)
      .then(async (response) => {
        if (!response.ok) throw new Error("Corpus service is unavailable");
        return response.json() as Promise<Corpus>;
      })
      .then(setCorpus)
      .catch(() => setCorpus(null));
  }, []);

  useEffect(() => {
    if (!token) {
      setHistoryItems([]);
      return;
    }
    fetch(`${API}/api/research/history?limit=15`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (res) => (res.ok ? ((await res.json()) as ResearchResult[]) : []))
      .then(setHistoryItems)
      .catch(() => undefined);
  }, [token]);

  useEffect(() => {
    setSidebarOpen(false);
    setHelpOpen(false);
    if (route.name === "research") document.title = "Legal research · Nyaya";
    const current = href(route);
    if (lastRouteHref.current === current) return;
    lastRouteHref.current = current;
    const main = mainRef.current;
    if (main) {
      main.classList.remove("route-enter");
      void main.offsetWidth;
      main.classList.add("route-enter");
    }
    window.scrollTo({ top: 0 });
    let tries = 0;
    const timer = window.setInterval(() => {
      const heading = document.getElementById("page-heading");
      tries += 1;
      if (heading || tries >= 30) {
        window.clearInterval(timer);
        (heading ?? mainRef.current)?.focus({ preventScroll: true });
      }
    }, 50);
    return () => window.clearInterval(timer);
  }, [route]);

  useEffect(() => {
    if (route.name !== "research") return;
    if (route.researchId) {
      if (result?.research_id === route.researchId) return;
      const saved = historyItems.find((item) => item.research_id === route.researchId);
      if (saved) {
        setResult(saved);
        setQuestion(saved.question);
        setError("");
      }
    }
  }, [route, historyItems]);

  useEffect(() => {
    if (route.name === "research" && !route.researchId && !loading) {
      setResult(null);
      setQuestion("");
    }
  }, [route]);

  useEffect(() => {
    if (!helpOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setHelpOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [helpOpen]);

  async function handleLogin(e?: FormEvent, presetEmail?: string, presetPass?: string) {
    e?.preventDefault();
    setAuthLoading(true);
    setAuthError("");
    try {
      const res = await login(presetEmail ?? email, presetPass ?? password);
      localStorage.setItem("nyaya_token", res.access_token);
      localStorage.setItem("nyaya_refresh", res.refresh_token);
      localStorage.setItem("nyaya_user", JSON.stringify(res.user));
      setToken(res.access_token);
      setRefreshToken(res.refresh_token);
      setUser(res.user);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setAuthLoading(false);
    }
  }

  async function handleLogout() {
    if (token && refreshToken) {
      await logout(refreshToken, token).catch(() => undefined);
    }
    localStorage.removeItem("nyaya_token");
    localStorage.removeItem("nyaya_refresh");
    localStorage.removeItem("nyaya_user");
    setToken(null);
    setRefreshToken(null);
    setUser(null);
  }

  async function submit(event?: FormEvent, prompt = question) {
    event?.preventDefault();
    const clean = prompt.trim();
    if (!clean || loading) return;
    setQuestion(clean);
    setLoading(true);
    setError("");
    setResult(null);
    setOpenSource(null);
    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (token) headers.Authorization = `Bearer ${token}`;
      const response = await fetch(`${API}/api/research`, {
        method: "POST",
        headers,
        body: JSON.stringify({ question: clean, k: 5 }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "Research request failed");
      const saved = body as ResearchResult;
      setResult(saved);
      setHistoryItems((items) => [saved, ...items.filter((i) => i.research_id !== saved.research_id)].slice(0, 15));
      if (saved.research_id) navigate({ name: "research", researchId: saved.research_id });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not reach the research service.");
    } finally {
      setLoading(false);
    }
  }

  async function handleResearchFeedback(feedback: "helpful" | "needs_review") {
    if (!token || !result?.research_id) return;
    try {
      const res = await fetch(`${API}/api/research/${result.research_id}/feedback`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ feedback }),
      });
      if (!res.ok) return;
      const updated = { ...result, feedback };
      setResult(updated);
      setHistoryItems((items) =>
        items.map((item) => (item.research_id === result.research_id ? updated : item)),
      );
    } catch {
      // ignore transient feedback failure
    }
  }

  const ready = Boolean(corpus?.indexed_records);
  const answerWithheld = Boolean(result && (result.abstained || result.answer_status === "withheld"));

  if (!token || !user) {
    return (
      <div className="login-shell">
        <section className="login-story" aria-labelledby="login-story-title">
          <div className="login-story-brand">
            <div className="brand-mark"><Scale size={19} strokeWidth={1.9} /></div>
            <span className="brand-name">nyaya<span>.</span></span>
          </div>
          <div className="login-story-copy">
            <span className="login-overline">LEGAL INTELLIGENCE&nbsp; / &nbsp;INDIA</span>
            <h2 id="login-story-title">Law, brought<br /><em>into focus.</em></h2>
            <p>Research Indian corporate law, review documents, and keep every decision connected to its evidence.</p>
          </div>
          <div className="legal-plate" aria-hidden="true">
            <div className="plate-lines" />
            <div className="legal-seal"><Scale size={39} strokeWidth={1.25} /></div>
            <div className="plate-caption"><span>NYAYA&nbsp; / &nbsp;RESEARCH</span><span>EST. IN EVIDENCE</span></div>
          </div>
          <div className="login-story-foot"><span>STATUTES</span><i /><span>MATTERS</span><i /><span>AUDIT TRAIL</span></div>
        </section>

        <main className="login-panel">
          <div className="login-card">
            <div className="login-card-heading">
              <span className="login-card-kicker">SECURE WORKSPACE</span>
              <h1>Welcome back.</h1>
              <p>Sign in to continue to your legal workspace.</p>
            </div>
          <form className="form-grid" onSubmit={(e) => void handleLogin(e)}>
            <label className="login-field"><span>Email address</span><input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
            <label className="login-field"><span>Password</span><input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
            {authError && <div className="error-banner"><X size={15} /> {authError}</div>}
            <button className="submit-button" style={{ justifyContent: "center" }} disabled={authLoading}>
              {authLoading ? "Signing in..." : "Sign in"}
            </button>
          </form>
          <div className="demo-accounts">
            <div className="demo-heading"><span className="section-overline">DEMO ACCESS</span><span>Choose a workspace role</span></div>
            <div className="demo-btns">
              <button type="button" className="ghost-btn" onClick={() => void handleLogin(undefined, "lawyer_a@nyaya.local", "LawyerAPass123!")}>
                Lawyer A
              </button>
              <button type="button" className="ghost-btn" onClick={() => void handleLogin(undefined, "lawyer_b@nyaya.local", "LawyerBPass123!")}>
                Lawyer B
              </button>
              <button type="button" className="ghost-btn" onClick={() => void handleLogin(undefined, "clerk@nyaya.local", "ClerkPass123!")}>
                Clerk
              </button>
              <button type="button" className="ghost-btn" onClick={() => void handleLogin(undefined, "admin@nyaya.local", "AdminPass123!")}>
                Admin
              </button>
            </div>
          </div>
          </div>
        </main>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <a
        className="skip-link"
        href="#main-content"
        onClick={(e) => { e.preventDefault(); mainRef.current?.focus(); }}
      >
        Skip to main content
      </a>
      <button className="mobile-menu" onClick={() => setSidebarOpen(true)} aria-label="Open menu" aria-expanded={sidebarOpen}><Menu size={20} /></button>
      {sidebarOpen && <button className="scrim" onClick={() => setSidebarOpen(false)} aria-label="Close menu" />}
      <aside className={`sidebar ${sidebarOpen ? "sidebar-open" : ""}`} aria-label="Main navigation">
        <div className="brand-row">
          <div className="brand-mark" aria-hidden="true"><Scale size={20} strokeWidth={2.2} /></div>
          <span className="brand-name">nyaya<span>.</span></span>
          <button className="icon-button sidebar-close" onClick={() => setSidebarOpen(false)} aria-label="Close menu"><X size={18} /></button>
        </div>

        {view === "matters" && user.role !== "clerk" ? (
          <a className="new-research" href={href({ name: "new-matter" })}>
            <Plus size={17} aria-hidden="true" /> New matter
          </a>
        ) : (
          <a className="new-research" href={href({ name: "research" })} onClick={() => { setResult(null); setQuestion(""); setError(""); }}>
            <Plus size={17} aria-hidden="true" /> New research
          </a>
        )}

        <nav className="main-nav" aria-label="Workspace">
          <a className={`nav-item ${view === "matters" ? "nav-active" : ""}`} href={href({ name: "matters" })} aria-current={view === "matters" ? "page" : undefined}>
            <Briefcase size={17} aria-hidden="true" /><span>My matters</span>
          </a>
          <a className={`nav-item ${view === "research" ? "nav-active" : ""}`} href={href({ name: "research" })} aria-current={view === "research" ? "page" : undefined}>
            <Search size={17} aria-hidden="true" /><span>Legal research</span>
          </a>
        </nav>

        <div className="history-block">
          <button
            className="history-toggle"
            aria-expanded={historyOpen}
            aria-controls="saved-research-list"
            onClick={() => setHistoryOpen((v) => !v)}
          >
            <span>Saved research</span>
            <ChevronDown size={15} aria-hidden="true" className={historyOpen ? "rotate" : ""} />
          </button>
          {historyOpen && (() => {
            const seen = new Set<string>();
            const unique = historyItems.filter((item) => {
              const key = item.question.trim().toLowerCase();
              if (seen.has(key)) return false;
              seen.add(key);
              return true;
            });
            const shown = historyExpanded ? unique : unique.slice(0, HISTORY_PREVIEW);
            return (
              <div id="saved-research-list">
                {unique.length ? (
                  <ul className="history-list">
                    {shown.map((item) => (
                      <li key={item.research_id ?? item.question}>
                        <a
                          className={`history-item ${route.name === "research" && route.researchId === item.research_id ? "history-active" : ""}`}
                          href={item.research_id ? href({ name: "research", researchId: item.research_id }) : href({ name: "research" })}
                          onClick={() => { if (!item.research_id) { setResult(item); setQuestion(item.question); } }}
                          title={item.question}
                        >
                          <Clock3 size={14} aria-hidden="true" /><span>{item.question}</span>
                        </a>
                      </li>
                    ))}
                  </ul>
                ) : <p className="empty-history">Your saved research will appear here.</p>}
                {unique.length > HISTORY_PREVIEW && (
                  <button className="history-more" onClick={() => setHistoryExpanded((v) => !v)}>
                    {historyExpanded ? "Show fewer" : `Show all ${unique.length}`}
                  </button>
                )}
              </div>
            );
          })()}
        </div>

        <div className="sidebar-bottom">
          <div className="profile-row">
            <div className="avatar" aria-hidden="true">{user.name[0]?.toUpperCase() || "U"}</div>
            <div className="profile-copy"><strong>{user.name}</strong><small>{user.role} · {user.email}</small></div>
          </div>
          <button className="nav-item" onClick={() => void handleLogout()}>
            <LogOut size={17} aria-hidden="true" /><span>Sign out</span>
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="breadcrumbs">
            <strong>{view === "matters" ? "Matters" : "Legal research"}</strong>
          </div>
          <div className="top-actions">
            <span className={`service-state ${ready ? "state-online" : ""}`} role="status">
              <i aria-hidden="true" />{ready ? "Corpus connected" : "Connecting to corpus"}
            </span>
            <div className="help-wrap">
              <button
                className="help-button"
                aria-label="Help"
                aria-expanded={helpOpen}
                aria-controls="help-panel"
                onClick={() => setHelpOpen((v) => !v)}
              >
                <CircleHelp size={18} aria-hidden="true" />
              </button>
              {helpOpen && (
                <div id="help-panel" className="help-panel" role="dialog" aria-label="How to use Nyaya">
                  <h2>How to use Nyaya</h2>
                  <ol>
                    <li><strong>Matters</strong> hold a client's documents, findings, reports and members.</li>
                    <li>Open a document to read its <strong>summary</strong>, <strong>ask</strong> it questions, or <strong>run a review</strong>.</li>
                    <li>Accept, edit or reject each finding. Approve the report when you're done.</li>
                    <li><strong>Legal research</strong> answers questions from the statute corpus, with checked quotes.</li>
                  </ol>
                  <p>Answers whose quotes can't be verified are withheld. Nyaya is not legal advice.</p>
                  <button className="ghost-btn" onClick={() => setHelpOpen(false)}>Close</button>
                </div>
              )}
            </div>
          </div>
        </header>

        <main id="main-content" className="content-wrap route-enter" ref={mainRef} tabIndex={-1}>
          {route.name !== "research" ? (
            <MatterWorkspace token={token} user={user} route={route} />
          ) : !result && !loading ? (
            <section className="welcome-view">
              <div className="research-intro">
                <div className="research-intro-copy">
                  <div className="eyebrow"><span className="eyebrow-line" /> THE RESEARCH DESK <span className="eyebrow-line" /></div>
                  <h1 id="page-heading" tabIndex={-1}>Find the law behind <em>your question.</em></h1>
                  <p className="hero-subtitle">A focused workspace for Indian corporate law. Ask in plain language; trace every answer back to its source.</p>
                </div>
                <aside className="collection-card" aria-label="Searchable legal collection">
                  <div className="collection-card-head"><span>INDIAN CORPORATE LAW</span><span className="collection-seal"><Scale size={18} /></span></div>
                  <div className="collection-count">{corpus ? corpus.indexed_records.toLocaleString() : "—"}</div>
                  <div className="collection-caption">passages in the searchable collection</div>
                  <div className="collection-rule" />
                  <div className={`collection-status ${ready ? "is-ready" : ""}`}><i />{ready ? "Collection connected" : "Connecting to collection"}</div>
                  {corpus?.historical_records ? <p className="collection-note">Includes {corpus.historical_records.toLocaleString()} Vaquill MCA notification and amendment fragments. These are not consolidated current Rules.</p> : <p className="collection-note">Answers are grounded in indexed source text, with citations shown alongside the response.</p>}
                </aside>
              </div>

              <div className="law-ticker" aria-label="Legal research topics">
                <div className="law-ticker-track" aria-hidden="true">
                  {[0, 1].map((copy) => <span className="law-ticker-group" key={copy}>
                    <span>STATUTES</span><i>§</i><span>CORPORATE LAW</span><i>§</i><span>SOURCE VERIFIED</span><i>§</i><span>INDIAN LEGISLATION</span><i>§</i><span>RESEARCH WITH EVIDENCE</span><i>§</i>
                  </span>)}
                </div>
              </div>

              <div className="research-workbench">
                <form className="question-card" onSubmit={(event) => submit(event)}>
                  <div className="compose-heading"><div><span className="compose-index">01 / START A SEARCH</span><label htmlFor="legal-question">What do you need to know?</label></div><span className="compose-tag">INDIA&nbsp; / &nbsp;CORPORATE</span></div>
                  <textarea id="legal-question" value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="Try a duty, filing requirement, threshold, or section..." rows={3} maxLength={2000} />
                  <div className="question-footer"><span><Sparkles size={14} /> Source-backed answers, with provisions to inspect</span><button className="submit-button" disabled={!question.trim() || loading || !ready}>Search the law <ArrowRight size={16} /></button></div>
                </form>

                <div className="suggestions"><div className="suggestion-heading"><span className="suggestion-label">A FEW PLACES TO BEGIN</span><span>Pick a question to search</span></div><div className="suggestion-list">{examples.map((item, index) => <button key={item} onClick={() => { setQuestion(item); void submit(undefined, item); }} disabled={!ready}><span className="prompt-number">0{index + 1}</span><span>{item}</span><ArrowRight size={15} /></button>)}</div></div>
              </div>
              {error && <div className="error-banner"><X size={16} />{error}</div>}
              {!ready && <p className="connect-note">Start the local API to connect your legal corpus.</p>}
            </section>
          ) : loading ? (
            <section className="loading-view"><div className="loader-mark"><Scale size={23} /></div><div className="loading-dots"><i /><i /><i /></div><h2>Searching the law</h2><p>Finding relevant provisions and preparing a source-grounded response.</p><div className="loading-query">“{question}”</div></section>
          ) : result ? (
            <section className="results-view">
              <a className="back-link" href={href({ name: "research" })} onClick={() => { setResult(null); setError(""); }}><ArrowLeft size={15} aria-hidden="true" /> New question</a>
              <div className="result-kicker"><span className="green-pip" /> RESEARCH RESPONSE <span className="result-divider">·</span>{result.retrieved_count} passages reviewed</div>
              <h1 id="page-heading" tabIndex={-1} className="result-question">{result.question}</h1>
              <div className="answer-panel">
                <div className="answer-heading"><div className="answer-icon"><Sparkles size={16} /></div><strong>{answerWithheld ? "Answer withheld" : "Answer"}</strong><span>{answerWithheld ? "Did not pass citation verification" : "Quotes and support verified"}</span></div>
                <div className="answer-body">{result.answer}</div>
                {answerWithheld && <div className="limitation-alert"><ShieldCheck size={17} /><span>{result.withheld_reason || "No verified source supports a generated answer."} The generated answer is not shown because it could not be grounded in the retrieved sources.</span></div>}
                {result.limitation && <p className="answer-limitation">{result.limitation}</p>}
                {result.research_id && (
                  <div className="row-actions" style={{ marginTop: 12 }}>
                    <button
                      type="button"
                      className={result.feedback === "helpful" ? "submit-button" : "ghost-btn"}
                      onClick={() => void handleResearchFeedback("helpful")}
                    >
                      Helpful
                    </button>
                    <button
                      type="button"
                      className={result.feedback === "needs_review" ? "submit-button" : "ghost-btn"}
                      onClick={() => void handleResearchFeedback("needs_review")}
                    >
                      Needs Review
                    </button>
                  </div>
                )}
              </div>
              <section className="workflow-panel" aria-labelledby="workflow-heading">
                <div className="workflow-heading"><div><span className="section-overline">PROCESS TRACE</span><h2 id="workflow-heading">What the system did</h2></div><span>For this response</span></div>
                <ol className="workflow-list">{result.workflow.map((step, index) => (
                  <li className="workflow-step" key={`${step.name}-${index}`}>
                    <span className={`workflow-status status-${step.status}`} aria-hidden="true">{step.status === "complete" ? "✓" : step.status === "skipped" ? "–" : "!"}</span>
                    <div><strong>{step.name}</strong><p>{step.detail}</p></div>
                    <span className={`workflow-state state-${step.status}`}>{step.status === "attention" ? "CHECK" : step.status.toUpperCase()}</span>
                  </li>
                ))}</ol>
              </section>
              <div className="source-section">
                <div className="source-heading"><div><span className="section-overline">EVIDENCE</span><h2>{answerWithheld ? "Passages found (not relied on)" : "Sources used"} <span>{result.citations.length}</span></h2></div><div className="sort-button">Retrieved for this question</div></div>
                {result.citations.length ? <div className="source-list">{result.citations.map((source) => {
                  const expanded = openSource === source.id;
                  return <article className={`source-card ${expanded ? "source-expanded" : ""}`} key={source.id}>
                    <button className="source-card-top" onClick={() => setOpenSource(expanded ? null : source.id)}>
                      <div className="source-badge"><BookOpen size={17} /></div>
                      <div className="source-main"><div className="source-kind">{source.act}{source.year ? ` · ${source.year}` : ""}</div><h3>{source.title || `Section ${source.section}`}</h3><div className="source-meta"><span>Section {source.section}</span>{source.source_publisher && <><b>·</b><span>{source.source_publisher}</span></>}</div></div>
                      <div className="source-relevance"><span>{answerWithheld ? "NOT RELIED ON" : source.quote_verified ? "QUOTE CHECKED" : "RETRIEVED"}</span><ChevronDown size={16} className={expanded ? "rotate" : ""} /></div>
                    </button>
                    {expanded && <div className="source-detail">{source.source_warning && <div className="answer-limitation">{source.source_warning}</div>}{source.quoted_passage && <><div className="source-text-label">{answerWithheld ? "QUOTE FOUND IN THIS SOURCE · ANSWER NOT SUPPORTED" : "QUOTE VERIFIED AGAINST THIS SOURCE"}</div><blockquote className="verified-quote">“{source.quoted_passage}”</blockquote></>}<div className="source-text-label">FULL SOURCE TEXT <span>{source.id}</span></div><blockquote>{source.text}</blockquote><div className="source-links">{source.source_url ? <a href={source.source_url} target="_blank" rel="noreferrer">Official source <ExternalLink size={13} /></a> : source.mirror_url ? <a href={source.mirror_url} target="_blank" rel="noreferrer">Dataset mirror <ExternalLink size={13} /></a> : <span className="no-link">No publisher URL in indexed metadata</span>}<span className="source-id">Source ID: {source.id}</span></div></div>}
                  </article>;
                })}</div> : <div className="no-sources"><BookOpen size={18} /><span>No provisions were cited. Try a more specific question or check the corpus coverage.</span></div>}
              </div>
              <div className="results-followup"><form onSubmit={(event) => submit(event)}><Search size={17} /><input value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="Ask a follow-up question..." /><button disabled={!question.trim() || loading} aria-label="Send question"><ArrowRight size={17} /></button></form></div>
            </section>
          ) : null}
          <footer className="page-footer"><span><ShieldCheck size={14} aria-hidden="true" /> AI research assistant · Not legal advice.</span> <span>Always verify the cited law and its current status.</span></footer>
        </main>
      </div>
    </div>
  );
}

export default App;
