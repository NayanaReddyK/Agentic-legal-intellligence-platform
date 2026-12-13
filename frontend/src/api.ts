export const API = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

export type User = {
  id: number;
  name: string;
  email: string;
  role: "admin" | "lawyer" | "clerk";
  status: string;
};

export type Matter = {
  id: number;
  title: string;
  reference: string;
  description: string;
  jurisdiction: string;
  client_name: string;
  status: string;
  permission: "owner" | "editor" | "viewer";
  created_at: string;
};

export type MatterMember = {
  user_id: number;
  name: string;
  email: string;
  role: string;
  permission: string;
};

export type MatterDocument = {
  id: number;
  matter_id: number;
  title: string;
  filename: string;
  doc_type: string;
  file_hash: string;
  version: number;
  status: string;
  page_count: number;
  clause_count: number;
  ocr_required: boolean;
  created_at: string;
  clauses?: {
    id: string;
    number: string;
    heading: string;
    text: string;
    page_start?: number | null;
    page_end?: number | null;
  }[];
};

export type Finding = {
  id: number;
  matter_id: number;
  document_id: number;
  clause_id: string | null;
  clause_heading: string;
  finding_type: string;
  basis: string;
  severity: string;
  issue: string;
  explanation: string;
  suggested_fix: string;
  citations: { act?: string; section?: string; title?: string; ref?: string; verdict?: string }[];
  status: string;
  validation_status: string;
  needs_human_review?: boolean;
  redraft?: {
    outcome: "accepted" | "unchecked" | "needs_human_review";
    proposed_clause: string | null;
    reason: string;
    critic_rounds: number;
    critic_retries: number;
  } | null;
  version: number;
  created_at: string;
};

export type Report = {
  id: number;
  matter_id: number;
  document_id: number | null;
  version: number;
  title: string;
  content_md: string;
  status: string;
  kind?: "review" | "draft";
  approved_by: number | null;
  approved_at: string | null;
  created_at: string;
};

export type Signer = { name: string; email: string };

export type SignatureEnvelope = {
  id: number;
  matter_id: number;
  report_id: number;
  envelope_id: string;
  status: string;
  signers: Signer[];
  sent_by: number;
  sent_at: string;
  status_checked_at: string | null;
  completed_at: string | null;
};

export type AuditEntry = {
  id: number;
  user_id: number | null;
  action: string;
  resource_type: string;
  resource_id: string;
  outcome: string;
  detail: Record<string, unknown>;
  created_at: string;
};

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (!(options.body instanceof FormData) && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(`${API}${path}`, { ...options, headers });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error((body as { detail?: string }).detail || `Request failed (${res.status})`);
  }
  return body as T;
}

export async function login(email: string, password: string) {
  return apiFetch<{
    access_token: string;
    refresh_token: string;
    user: User;
  }>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
}

export async function logout(refreshToken: string, token: string) {
  return apiFetch<{ status: string }>(
    "/auth/logout",
    { method: "POST", body: JSON.stringify({ refresh_token: refreshToken }) },
    token,
  );
}

export async function listMatters(token: string) {
  return apiFetch<Matter[]>("/matters", {}, token);
}

export async function getMatter(matterId: number, token: string) {
  return apiFetch<Matter>(`/matters/${matterId}`, {}, token);
}

export async function getDocument(docId: number, token: string) {
  return apiFetch<MatterDocument & { preamble?: string }>(`/documents/${docId}`, {}, token);
}

export async function createMatter(
  payload: { title: string; reference: string; description: string; client_name: string },
  token: string,
) {
  return apiFetch<Matter>("/matters", { method: "POST", body: JSON.stringify(payload) }, token);
}

export async function deleteMatter(matterId: number, token: string) {
  return apiFetch<{ status: string; matter_id: number }>(
    `/matters/${matterId}`,
    { method: "DELETE" },
    token,
  );
}

export async function listMembers(matterId: number, token: string) {
  return apiFetch<MatterMember[]>(`/matters/${matterId}/members`, {}, token);
}

export async function addMember(
  matterId: number,
  payload: { user_email: string; permission: string },
  token: string,
) {
  return apiFetch<MatterMember>(
    `/matters/${matterId}/members`,
    { method: "POST", body: JSON.stringify(payload) },
    token,
  );
}

export async function listDocuments(matterId: number, token: string) {
  return apiFetch<MatterDocument[]>(`/matters/${matterId}/documents`, {}, token);
}

export async function uploadDocument(matterId: number, file: File, token: string) {
  const form = new FormData();
  form.append("file", file);
  form.append("title", file.name);
  return apiFetch<MatterDocument>(
    `/matters/${matterId}/documents`,
    { method: "POST", body: form },
    token,
  );
}

export async function downloadDocument(docId: number, filename: string, token: string) {
  const res = await fetch(`${API}/documents/${docId}/download`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error("Download failed");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export async function deleteDocument(docId: number, token: string) {
  return apiFetch<{ status: string; document_id: number }>(
    `/documents/${docId}`,
    { method: "DELETE" },
    token,
  );
}

export type SummarySection = { text: string; clause_refs: string[] };

export type DocumentSummary = {
  overview: string;
  parties: { name: string; role: string }[];
  term: SummarySection;
  payment: SummarySection;
  key_obligations: { party: string; obligation: string; clause_refs: string[] }[];
  termination: SummarySection;
  risks: {
    risk: string;
    detail: string;
    severity: string;
    clause_refs: string[];
    review_status: string;
    validation_status: string;
    source: "review" | "model";
  }[];
  risks_source: "review_findings" | "model";
  generated_at: string;
  disclaimer: string;
};

export type LawMode = "auto" | "on" | "off";

export type DocumentAnswer = {
  document_id: number;
  question: string;
  answer: string;
  limitation: string;
  answer_status: "grounded" | "withheld";
  withheld_reason: string;
  document_citations: {
    id: string;
    clause_id: string;
    label: string;
    page_start: number | null;
    page_end: number | null;
    quote: string;
    quote_verified: boolean;
  }[];
  law_citations: {
    id: string;
    act: string;
    year: string | number;
    section: string;
    title: string;
    quote: string;
    source_url: string;
    source_warning: string;
    quote_verified: boolean;
  }[];
  law_consulted: boolean;
  retrieved_passages: { id: string; clause_id: string; label: string }[];
  workflow: { name: string; status: string; detail: string }[];
};

export async function getDocumentSummary(matterId: number, docId: number, token: string) {
  return apiFetch<{ document_id: number; summary: DocumentSummary | null }>(
    `/matters/${matterId}/documents/${docId}/summary`,
    {},
    token,
  );
}

export async function generateDocumentSummary(matterId: number, docId: number, token: string) {
  return apiFetch<{ document_id: number; summary: DocumentSummary }>(
    `/matters/${matterId}/documents/${docId}/summary`,
    { method: "POST" },
    token,
  );
}

export async function askDocument(
  matterId: number,
  docId: number,
  question: string,
  lawMode: LawMode,
  token: string,
) {
  return apiFetch<DocumentAnswer>(
    `/matters/${matterId}/documents/${docId}/ask`,
    { method: "POST", body: JSON.stringify({ question, law_mode: lawMode }) },
    token,
  );
}

export type AnalysisTask =
  | "full_review"
  | "contract_review"
  | "compliance_check"
  | "case_analysis"
  | "metadata_only";

export type DraftTemplate = {
  template_id: string;
  title: string;
  version: string;
  slots: string[];
  clauses: { id: string; required: boolean }[];
};

export type DraftResult = {
  template_id: string;
  template_version: string;
  position: string;
  draft_md: string;
  unfilled_slots: string[];
  consistency_passed: boolean;
};

export type RedlineResult = {
  clause_id: string;
  original_clause: string;
  proposed_clause: string | null;
  reason: string;
  status: string;
  recheck_rounds: number;
  recheck_passed: boolean | null;
};

export async function analyzeDocument(
  docId: number,
  token: string,
  task: AnalysisTask = "full_review",
  userParty?: string,
  redactPii = false,
) {
  return apiFetch<{
    run_id: number;
    steps: string[];
    findings: Finding[];
    report: Report;
  }>(
    `/documents/${docId}/analyze`,
    {
      method: "POST",
      body: JSON.stringify({
        task,
        user_party: userParty?.trim() || null,
        redact_pii: redactPii,
      }),
    },
    token,
  );
}

export async function listDraftTemplates(token: string) {
  return apiFetch<DraftTemplate[]>("/drafting/templates", {}, token);
}

export async function generateDraft(
  payload: {
    template_id: string;
    slots: Record<string, string>;
    position: "preferred" | "fallback";
    include_optional: string[];
  },
  token: string,
) {
  return apiFetch<DraftResult>(
    "/drafting/generate",
    { method: "POST", body: JSON.stringify(payload) },
    token,
  );
}

export async function exportDraftDocx(title: string, draftMd: string, token: string) {
  const res = await fetch(`${API}/drafting/export`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ title, draft_md: draftMd }),
  });
  if (!res.ok) throw new Error("DOCX export failed");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${title.replace(/[^a-zA-Z0-9_-]+/g, "_")}_DRAFT.docx`;
  a.click();
  URL.revokeObjectURL(url);
}

export async function draftRedline(
  payload: {
    finding_id: number;
    original_clause: string;
    finding_issue: string;
    suggested_fix: string;
    clause_id?: string;
    clause_heading?: string;
    clause_type?: string;
    position?: "preferred" | "fallback";
    user_party?: string;
  },
  token: string,
) {
  return apiFetch<RedlineResult>(
    "/drafting/redline",
    { method: "POST", body: JSON.stringify(payload) },
    token,
  );
}

export async function listFindings(matterId: number, token: string) {
  return apiFetch<Finding[]>(`/matters/${matterId}/findings`, {}, token);
}

export async function reviewFinding(
  findingId: number,
  payload: { decision: "accepted" | "rejected" | "edited"; edited_fix?: string; comment?: string },
  token: string,
) {
  return apiFetch<Finding>(
    `/findings/${findingId}/review`,
    { method: "POST", body: JSON.stringify(payload) },
    token,
  );
}

export async function listReports(matterId: number, token: string) {
  return apiFetch<Report[]>(`/matters/${matterId}/reports`, {}, token);
}

export async function approveReport(
  reportId: number,
  payload: { content_md?: string; comment?: string },
  token: string,
) {
  return apiFetch<Report>(
    `/reports/${reportId}/approve`,
    { method: "POST", body: JSON.stringify(payload) },
    token,
  );
}

export async function saveDraftToMatter(
  matterId: number,
  payload: { title: string; content_md: string },
  token: string,
) {
  return apiFetch<Report>(
    `/matters/${matterId}/drafts`,
    { method: "POST", body: JSON.stringify(payload) },
    token,
  );
}

export async function getEsignStatus(token: string) {
  return apiFetch<{ configured: boolean; base_path: string | null }>("/esign/status", {}, token);
}

export async function listSignatures(matterId: number, token: string) {
  return apiFetch<SignatureEnvelope[]>(`/matters/${matterId}/signatures`, {}, token);
}

export async function sendForSignature(reportId: number, signers: Signer[], token: string) {
  return apiFetch<SignatureEnvelope>(
    `/reports/${reportId}/signature`,
    { method: "POST", body: JSON.stringify({ signers }) },
    token,
  );
}

export async function refreshSignature(signatureId: number, token: string) {
  return apiFetch<SignatureEnvelope>(`/signatures/${signatureId}/refresh`, { method: "POST" }, token);
}

export async function getMatterAudit(matterId: number, token: string) {
  return apiFetch<AuditEntry[]>(`/matters/${matterId}/audit`, {}, token);
}
