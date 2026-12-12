// Typed API client. The token lives in localStorage; every request sends it.

export type Role = 'requester' | 'pm' | 'engineer' | 'approver' | 'compliance' | 'admin'

export interface User {
  id: number
  email: string
  name: string
  role: Role
  team: string
  title: string
  avatar_color: string
}

export interface Session {
  access_token: string
  user: User
  permissions: string[]
}

export interface AgentQuestion {
  text: string
  fact_key: string
  why?: string
  options?: string[]
}

/** Structured meta on messages. `kind` decides how the chat renders the message. */
export interface MessageMeta {
  kind?: 'question' | 'reply' | 'classification' | 'escalation' | 'approval_requested' | 'approval_decided' | 'finding' | 'pr' | 'conflict' | 'conflict_resolved' | 'ticket' | 'ack' | string
  questions?: AgentQuestion[]
  // classification events
  label?: string
  previous_label?: string | null
  confidence?: number
  rationale?: string
  sufficiency?: string
  trigger?: string
  decided_by?: string
  actor_name?: string
  version?: number
  stage_from?: string
  stage_to?: string
  // escalation
  reason?: string
  to_role?: string
  source?: string
  // finding (conclude_investigation)
  outcome?: 'fix_code' | 'no_code_change'
  root_cause?: string
  evidence?: { id: number; tool: string; summary: string }[]
  next_steps?: string[]
  // pr (open_pr)
  pr_url?: string
  branch?: string
  title?: string
  local?: boolean
  files?: string[]
  attempt_no?: number
  [key: string]: unknown
}

export interface Message {
  id: number
  case_id: number
  author_type: 'user' | 'agent' | 'system'
  author_id: number | null
  author: User | null
  content: string
  meta: MessageMeta
  created_at: string
}

export interface Classification {
  id: number
  version: number
  label: string
  confidence: number
  rationale: string
  alt_label: string
  trigger: string
  decided_by: string
  superseded_by: number | null
  created_at: string
}

export interface Fact {
  id: number
  key: string
  value: string
  confidence: number
  source_type: string
  source_ref: string
  status: string
  created_at: string
}

export interface CaseSummary {
  id: number
  key: string
  title: string
  stage: string
  type: string
  priority: string
  requester: User
  agent_busy: boolean
  cost_usd: number
  created_at: string
  updated_at: string
}

export interface CaseDetail extends CaseSummary {
  summary: string
  tokens_in: number
  tokens_out: number
  owner: User | null
  messages: Message[]
  classifications: Classification[]
  facts: Fact[]
}

export interface Step {
  id: number
  run_id: number
  step_no: number
  kind: string
  model: string
  tool_name: string
  tool_args: Record<string, unknown>
  result_status: string
  result_preview: string
  reasoning: string
  tokens_in: number
  tokens_out: number
  cost_usd: number
  latency_ms: number
  created_at: string
}

export interface Evidence {
  id: number
  tool: string
  input: Record<string, unknown>
  output: string
  summary: string
  created_at: string
}

export interface Hypothesis {
  id: number
  statement: string
  rank: number
  status: 'open' | 'weakened' | 'confirmed' | 'rejected' | string
  evidence_for: number[]
  evidence_against: number[]
  notes: string
  created_at: string
  updated_at: string
}

export interface FixAttempt {
  id: number
  hypothesis_id: number | null
  attempt_no: number
  branch: string
  edits: { path: string; search: string; replace: string; summary?: string }[]
  diff: string
  test_command: string
  test_passed: boolean | null
  test_output: string
  pr_url: string
  status: 'draft' | 'tested' | 'failed' | 'pr_open' | 'pr_local' | string
  created_at: string
}

export interface Investigation {
  hypotheses: Hypothesis[]
  evidence: Evidence[]
  fix_attempts: FixAttempt[]
  max_fix_attempts: number
}

export interface AuditEntry {
  id: number
  case_id: number | null
  actor_type: string
  actor_id: string
  action: string
  payload: Record<string, unknown>
  hash: string
  created_at: string
}

export interface KnowledgeItem {
  id: number
  kind: string
  title: string
  body: string
  tags: string[]
  source: string
  authority: number
  version: number
  effective_from: string | null
  effective_to: string | null
}

export interface Fault {
  name: string
  label: string
  group: string
  enabled: boolean
}

export interface Platform {
  models: { agent: string; strong: string; cheap: string }
  llm_configured: boolean
  github_configured: boolean
  budgets: Record<string, number>
}

/* ------------------------------------------------------------------ product (PRD, decisions, conflicts) */
export interface UserRef {
  id: number
  name: string
  role: Role
  team: string
  avatar_color: string
}

export interface Decision {
  id: number
  topic: string
  statement: string
  status: 'proposed' | 'agreed' | 'superseded' | 'rejected' | string
  source_user: UserRef | null
  source_message_id: number | null
  approved_by: UserRef | null
  supersedes_id: number | null
  rationale: string
  created_at: string
}

export interface PrdItem {
  decision_id: number
  topic: string
  statement: string
  source: string
  rationale?: string
}

export interface PrdBody {
  problem?: string
  affected_users?: string
  current_workaround?: string
  impact?: string
  success_metrics?: string[]
  requirements?: PrdItem[]
  proposed?: PrdItem[]
  conflicts?: { conflict_id: number; topic: string; agreed: string; agreed_by: string; incoming: string; incoming_by: string; suggestion: string }[]
  alternatives?: { option: string; tradeoffs?: string; recommended?: boolean }[]
  existing_capabilities?: string[]
  acceptance_criteria?: string[]
  edge_cases?: string[]
  dependencies?: string[]
  open_questions?: string[]
  out_of_scope?: string[]
  change_summary?: string
  requirements_changed_since_approval?: boolean | null
}

export interface Prd {
  id: number
  version: number
  title: string
  body: PrdBody
  status: 'draft' | 'in_review' | 'approved' | 'superseded' | 'changes_requested' | string
  approved_by: UserRef | null
  approved_at: string | null
  created_at: string
}

export interface Conflict {
  id: number
  case_id: number
  topic: string
  summary: string
  suggestion: string
  status: 'open' | 'resolved'
  outcome: '' | 'keep_existing' | 'accept_new' | 'combine'
  resolution: string
  existing: Decision
  incoming: Decision
  winning: Decision | null
  resolved_by: UserRef | null
  resolved_at: string | null
  created_at: string
  case_key: string
  case_title: string
}

export interface Approval {
  id: number
  case_id: number
  kind: string
  title: string
  details: { prd_id?: number; version?: number; summary?: string; tool?: string; why?: string; [k: string]: unknown }
  requested_from_role: Role
  status: 'pending' | 'approved' | 'rejected' | 'expired'
  decided_by: UserRef | null
  reason: string
  created_at: string
  decided_at: string | null
  case_key: string
  case_title: string
  requester: UserRef | null
  can_decide: boolean
  prd: Prd | null
}

export interface Ticket {
  id: number
  key: string
  title: string
  description: string
  acceptance_criteria: string[]
  status: string
  depends_on: string[]
  prd_version: number | null
  created_at: string
}

export interface Product {
  prds: Prd[]
  decisions: Decision[]
  conflicts: Conflict[]
  approvals: Approval[]
  tickets: Ticket[]
}

export interface PrdDiffSection {
  key: string
  title: string
  changed: boolean
  lines: { op: 'same' | 'added' | 'removed'; text: string }[]
}

const TOKEN_KEY = 'credresolve.token'

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const token = tokenStore.get()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  const res = await fetch(path, { ...init, headers })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* not json */
    }
    if (res.status === 401) tokenStore.clear()
    throw new ApiError(res.status, detail)
  }
  return res.status === 204 ? (undefined as T) : res.json()
}

export const api = {
  login: (email: string, password: string) =>
    request<Session>('/api/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) }),
  me: () => request<Session>('/api/auth/me'),
  demoUsers: () => request<User[]>('/api/auth/demo-users'),
  health: () => request<{ status: string; llm_configured: boolean; llm_provider: string }>('/api/health'),
  platform: () => request<Platform>('/api/platform'),

  cases: (scope: 'mine' | 'all' = 'mine') => request<CaseSummary[]>(`/api/cases?scope=${scope}`),
  case: (id: number) => request<CaseDetail>(`/api/cases/${id}`),
  createCase: (message: string) =>
    request<CaseDetail>('/api/cases', { method: 'POST', body: JSON.stringify({ message }) }),
  sendMessage: (id: number, content: string) =>
    request<Message>(`/api/cases/${id}/messages`, { method: 'POST', body: JSON.stringify({ content }) }),
  overrideClassification: (id: number, label: string, reason: string) =>
    request<Classification>(`/api/cases/${id}/classification/override`, {
      method: 'POST',
      body: JSON.stringify({ label, reason }),
    }),
  steps: (id: number) => request<Step[]>(`/api/cases/${id}/steps`),
  timeline: (id: number) => request<AuditEntry[]>(`/api/cases/${id}/timeline`),
  investigation: (id: number) => request<Investigation>(`/api/cases/${id}/investigation`),

  product: (id: number) => request<Product>(`/api/cases/${id}/product`),
  prdDiff: (id: number, from: number, to: number) =>
    request<{ from_version: number; to_version: number; sections: PrdDiffSection[] }>(
      `/api/cases/${id}/prd/diff?from_version=${from}&to_version=${to}`,
    ),
  conflicts: (state: 'open' | 'resolved' | 'all' = 'open') => request<Conflict[]>(`/api/conflicts?state=${state}`),
  resolveConflict: (id: number, outcome: string, rationale: string, statement = '') =>
    request<Conflict>(`/api/conflicts/${id}/resolve`, { method: 'POST', body: JSON.stringify({ outcome, rationale, statement }) }),
  approvals: (state: 'pending' | 'approved' | 'rejected' | 'all' = 'pending') => request<Approval[]>(`/api/approvals?state=${state}`),
  decideApproval: (id: number, decision: 'approve' | 'reject', reason: string) =>
    request<Approval>(`/api/approvals/${id}/decide`, { method: 'POST', body: JSON.stringify({ decision, reason }) }),
  inbox: () => request<{ approvals: number; conflicts: number; total: number }>('/api/inbox/summary'),

  knowledge: (kind?: string) => request<KnowledgeItem[]>(`/api/knowledge${kind ? `?kind=${kind}` : ''}`),
  faults: () => request<Fault[]>('/api/faults'),
  setFault: (name: string, enabled: boolean) =>
    request<{ ok: boolean }>('/api/faults', { method: 'POST', body: JSON.stringify({ name, enabled }) }),
  verifyAudit: () => request<{ ok: boolean; checked: number; broken_at?: number }>('/api/audit/verify'),
}

/** Subscribe to a case's live event stream. Returns an unsubscribe function. */
export function subscribeCase(
  caseId: number,
  onEvent: (event: string, data: unknown) => void,
): () => void {
  const token = tokenStore.get()
  const es = new EventSource(`/api/cases/${caseId}/stream?access_token=${encodeURIComponent(token ?? '')}`)
  const events = ['message.created', 'run.started', 'run.finished', 'step', 'case.updated', 'classification', 'evidence', 'hypothesis', 'fix_attempt', 'product']
  for (const name of events) {
    es.addEventListener(name, (e) => {
      try {
        onEvent(name, JSON.parse((e as MessageEvent).data))
      } catch {
        onEvent(name, null)
      }
    })
  }
  return () => es.close()
}
