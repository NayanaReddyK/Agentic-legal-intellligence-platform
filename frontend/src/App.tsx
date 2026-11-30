import { useEffect, useState, type FormEvent } from "react";
import {
  ArrowLeft, ArrowRight, BookOpen, ChevronDown,
  CircleHelp, Clock3, ExternalLink, FileText, Gavel, Menu, Plus,
  Scale, Search, Settings2, ShieldCheck, Sparkles, X,
} from "lucide-react";

const API = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

type Citation = {
  id: string; act: string; year?: string | number | null; section: string;
  title: string; text: string; source_url?: string; mirror_url?: string;
  source_publisher?: string; distance?: number | null;
  source_warning?: string;
  quoted_passage?: string; quote_verified?: boolean;
};
type ResearchResult = {
  question: string; answer: string; limitation: string; citations: Citation[];
  abstained: boolean; retrieved_count: number; workflow: WorkflowStep[];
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
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<ResearchResult | null>(null);
  const [corpus, setCorpus] = useState<Corpus | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [openSource, setOpenSource] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [recent, setRecent] = useState<string[]>([]);

  useEffect(() => {
    fetch(`${API}/api/corpus`)
      .then(async (response) => {
        if (!response.ok) throw new Error("Corpus service is unavailable");
        return response.json() as Promise<Corpus>;
      })
      .then(setCorpus)
      .catch(() => setCorpus(null));
  }, []);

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
      const response = await fetch(`${API}/api/research`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: clean, k: 5 }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "Research request failed");
      setResult(body as ResearchResult);
      setRecent((items) => [clean, ...items.filter((item) => item !== clean)].slice(0, 5));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not reach the research service.");
    } finally {
      setLoading(false);
    }
  }

  const ready = Boolean(corpus?.indexed_records);

  return (
    <div className="app-shell">
      <button className="mobile-menu" onClick={() => setSidebarOpen(true)} aria-label="Open menu"><Menu size={20} /></button>
      {sidebarOpen && <button className="scrim" onClick={() => setSidebarOpen(false)} aria-label="Close menu" />}
      <aside className={`sidebar ${sidebarOpen ? "sidebar-open" : ""}`}>
        <div className="brand-row">
          <div className="brand-mark"><Scale size={20} strokeWidth={2.2} /></div>
          <span className="brand-name">nyaya<span>.</span></span>
          <button className="icon-button sidebar-close" onClick={() => setSidebarOpen(false)} aria-label="Close menu"><X size={18} /></button>
        </div>

        <button className="new-research" onClick={() => { setResult(null); setQuestion(""); setError(""); }}>
          <Plus size={17} /> New research
        </button>

        <div className="nav-label">WORKSPACE</div>
        <nav className="main-nav">
          <button className="nav-item nav-active"><Search size={17} /><span>Legal research</span><span className="active-dot" /></button>
          <button className="nav-item" title="Coming soon" disabled style={{ cursor: "not-allowed", opacity: 0.62 }}><BookOpen size={17} /><span>Research library</span><span className="soon-tag">Soon</span></button>
          <button className="nav-item" title="Coming soon" disabled style={{ cursor: "not-allowed", opacity: 0.62 }}><FileText size={17} /><span>Saved research</span><span className="soon-tag">Soon</span></button>
        </nav>

        <div className="history-block">
          <div className="nav-label history-label">RECENT QUESTIONS</div>
          {recent.length ? recent.map((item, index) => (
            <button key={`${item}-${index}`} className="history-item" onClick={() => submit(undefined, item)} title={item}>
              <Clock3 size={14} /><span>{item}</span>
            </button>
          )) : <p className="empty-history">Your recent questions will appear here.</p>}
        </div>

        <div className="sidebar-bottom">
          <div className="plan-card"><div className="plan-icon"><ShieldCheck size={17} /></div><div><strong>Research preview</strong><small>Limited Indian law corpus</small></div><ChevronDown size={15} /></div>
          <button className="nav-item"><Settings2 size={17} /><span>Settings</span></button>
          <button className="nav-item"><CircleHelp size={17} /><span>Help & feedback</span></button>
          <div className="profile-row"><div className="avatar">N</div><div className="profile-copy"><strong>Nayana</strong><small>Personal workspace</small></div><button className="icon-button" aria-label="Profile options"><ChevronDown size={16} /></button></div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumbs"><span>Workspace</span><span className="crumb-slash">/</span><strong>Legal research</strong></div>
          <div className="top-actions"><span className={`service-state ${ready ? "state-online" : ""}`}><i />{ready ? "Corpus connected" : "Connecting to corpus"}</span><button className="help-button" title="Research help"><CircleHelp size={18} /></button></div>
        </header>

        <div className="content-wrap">
          {!result && !loading ? (
            <section className="welcome-view">
              <div className="eyebrow"><span className="eyebrow-line" /> INDIAN CORPORATE LAW <span className="eyebrow-line" /></div>
              <div className="hero-icon"><Gavel size={23} /></div>
              <h1>Legal research,<br /><em>with its sources.</em></h1>
              <p className="hero-subtitle">Ask a question. Get an answer grounded in the law,<br className="desktop-break" /> with the provisions behind it.</p>
              {corpus && <div className="corpus-coverage"><strong>{corpus.indexed_records.toLocaleString()} legal text chunks in the searchable collection</strong>{Boolean(corpus.historical_records) && <span>{corpus.historical_records?.toLocaleString()} Vaquill MCA notification/amendment fragments are searched for Rules-related questions; they are not consolidated current Rules.</span>}</div>}

              <form className="question-card" onSubmit={(event) => submit(event)}>
                <label htmlFor="legal-question">What would you like to research?</label>
                <textarea id="legal-question" value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="Ask about a company law provision, requirement, or duty..." rows={3} maxLength={2000} />
                <div className="question-footer"><span><Sparkles size={14} /> Answers are grounded in indexed source text</span><button className="submit-button" disabled={!question.trim() || loading || !ready}>Research <ArrowRight size={16} /></button></div>
              </form>

              <div className="suggestions"><span className="suggestion-label">TRY ASKING</span><div className="suggestion-list">{examples.map((item) => <button key={item} onClick={() => { setQuestion(item); void submit(undefined, item); }} disabled={!ready}>{item}<ArrowRight size={13} /></button>)}</div></div>
              {error && <div className="error-banner"><X size={16} />{error}</div>}
              {!ready && <p className="connect-note">Start the local API to connect your legal corpus.</p>}
            </section>
          ) : loading ? (
            <section className="loading-view"><div className="loader-mark"><Scale size={23} /></div><div className="loading-dots"><i /><i /><i /></div><h2>Searching the law</h2><p>Finding relevant provisions and preparing a source-grounded response.</p><div className="loading-query">“{question}”</div></section>
          ) : result ? (
            <section className="results-view">
              <button className="back-link" onClick={() => { setResult(null); setError(""); }}><ArrowLeft size={15} /> New question</button>
              <div className="result-kicker"><span className="green-pip" /> RESEARCH RESPONSE <span className="result-divider">·</span>{result.retrieved_count} passages reviewed</div>
              <h1 className="result-question">{result.question}</h1>
              <div className="answer-panel">
                <div className="answer-heading"><div className="answer-icon"><Sparkles size={16} /></div><strong>Answer</strong><span>Uses retrieved text</span></div>
                <div className="answer-body">{result.answer}</div>
                {result.abstained && <div className="limitation-alert"><ShieldCheck size={17} /><span>No source was cited for this response. The available corpus may not contain enough evidence to answer.</span></div>}
                {result.limitation && <p className="answer-limitation">{result.limitation}</p>}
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
                <div className="source-heading"><div><span className="section-overline">EVIDENCE</span><h2>Sources used <span>{result.citations.length}</span></h2></div><div className="sort-button">Retrieved for this question</div></div>
                {result.citations.length ? <div className="source-list">{result.citations.map((source) => {
                  const expanded = openSource === source.id;
                  return <article className={`source-card ${expanded ? "source-expanded" : ""}`} key={source.id}>
                    <button className="source-card-top" onClick={() => setOpenSource(expanded ? null : source.id)}>
                      <div className="source-badge"><BookOpen size={17} /></div>
                      <div className="source-main"><div className="source-kind">{source.act}{source.year ? ` · ${source.year}` : ""}</div><h3>{source.title || `Section ${source.section}`}</h3><div className="source-meta"><span>Section {source.section}</span>{source.source_publisher && <><b>·</b><span>{source.source_publisher}</span></>}</div></div>
                      <div className="source-relevance"><span>{source.quote_verified ? "QUOTE CHECKED" : "RETRIEVED"}</span><ChevronDown size={16} className={expanded ? "rotate" : ""} /></div>
                    </button>
                    {expanded && <div className="source-detail">{source.source_warning && <div className="answer-limitation">{source.source_warning}</div>}{source.quoted_passage && <><div className="source-text-label">QUOTE VERIFIED AGAINST THIS SOURCE</div><blockquote className="verified-quote">“{source.quoted_passage}”</blockquote></>}<div className="source-text-label">FULL SOURCE TEXT <span>{source.id}</span></div><blockquote>{source.text}</blockquote><div className="source-links">{source.source_url ? <a href={source.source_url} target="_blank" rel="noreferrer">Official source <ExternalLink size={13} /></a> : source.mirror_url ? <a href={source.mirror_url} target="_blank" rel="noreferrer">Dataset mirror <ExternalLink size={13} /></a> : <span className="no-link">No publisher URL in indexed metadata</span>}<span className="source-id">Source ID: {source.id}</span></div></div>}
                  </article>;
                })}</div> : <div className="no-sources"><BookOpen size={18} /><span>No provisions were cited. Try a more specific question or check the corpus coverage.</span></div>}
              </div>
              <div className="results-followup"><form onSubmit={(event) => submit(event)}><Search size={17} /><input value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="Ask a follow-up question..." /><button disabled={!question.trim() || loading} aria-label="Send question"><ArrowRight size={17} /></button></form></div>
            </section>
          ) : null}
          <footer className="page-footer"><span><ShieldCheck size={14} /> AI research assistant · Not legal advice</span><span>Always verify the cited law and its current status.</span></footer>
        </div>
      </main>
    </div>
  );
}

export default App;
