// Calls to the ResolveFlow API through the dev server's /api proxy.
// The demo customer and staff id are development identities: the API only accepts them there.

export const DEMO_CUSTOMER = 'CUST-DEMO-VOICE'
export const STAFF_ID = 'demo-staff'

const customerHeaders = { 'X-Demo-Customer-Ref': DEMO_CUSTOMER }
const staffHeaders = { 'X-Staff-Id': STAFF_ID }

export type Stage = 'intake' | 'confirm' | 'choose' | 'confirm_choice' | 'done'

export type DialogState = {
  stage: Stage
  said: string[]
  fields: Record<string, unknown> | null
  language: 'ar' | 'en' | null
  case_id: string | null
  proposal_id: string | null
  history: string[]
}

export type CaseSummary = { case_id: string; state: string; state_version: number }

export type DialogReply = { state: DialogState; say: string; case: CaseSummary | null }

export type Heard = { text: string; language: string; alternatives: string[] }

export type CaseRow = {
  case_id: string
  case_number: string
  state: string
  language: string
  order_number: string | null
  issue_type: string | null
  customer: string | null
  created_at: string
  updated_at: string
  agents_done: number
  agents_planned: number
}

export type AgentStatus = {
  role: string
  status: 'planned' | 'done' | 'failed'
  summary: string | null
  missing_evidence: string[]
  conflicts: string[]
  recommended_remedy: string | null
  failure: string | null
}

export type TimelineEntry = {
  sequence: number
  event_type: string
  actor_type: string
  actor_id: string
  occurred_at: string
  detail: Record<string, unknown>
}

export type Claim = {
  claimed_by: string | null
  lease_expires_at: string | null
  closed_by: string | null
  resolution: string | null
}

export type CaseDetail = {
  case_id: string
  case_number: string
  state: string
  language: string
  order_number: string | null
  issue_type: string | null
  item: string | null
  quantity: number | null
  reason: string | null
  priority: string
  handoff_note: string | null
  customer: string | null
  description: string | null
  decision: {
    eligible?: boolean
    reason_codes?: string[]
    permitted_remedies?: string[]
    escalates?: boolean
  } | null
  offers: {
    remedy: string
    amount_minor: number
    currency: string
    quantity: number | null
    destination_masked: string
  }[]
  agents: AgentStatus[]
  reconciliation: { escalate?: boolean; reason?: string | null; notes?: string[] } | null
  claim: Claim
  timeline: TimelineEntry[]
}

async function readJson<T>(response: Response): Promise<T> {
  const body = (await response.json().catch(() => ({}))) as { detail?: unknown }
  if (!response.ok) {
    const detail = typeof body.detail === 'string' ? body.detail : `HTTP ${response.status}`
    throw new Error(detail)
  }
  return body as T
}

export async function converse(
  text: string,
  state: DialogState | null,
  alternatives: string[] = [],
): Promise<DialogReply> {
  const body: Record<string, unknown> = { text }
  if (state) body.state = state
  if (alternatives.length) body.alternatives = alternatives.slice(0, 2)
  const response = await fetch('/api/complaints/conversation', {
    method: 'POST',
    headers: { ...customerHeaders, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  return readJson<DialogReply>(response)
}

export async function hear(wav: Blob): Promise<Heard> {
  const response = await fetch('/api/complaints/speech', {
    method: 'POST',
    headers: { ...customerHeaders, 'Content-Type': 'audio/wav' },
    body: wav,
  })
  return readJson<Heard>(response)
}

export async function speak(
  text: string,
  language: 'ar' | 'en',
): Promise<{ audio: Blob; provider: string } | null> {
  const response = await fetch('/api/complaints/speak', {
    method: 'POST',
    headers: { ...customerHeaders, 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: text.slice(0, 600), language }),
  })
  if (!response.ok) return null
  return { audio: await response.blob(), provider: response.headers.get('X-Tts-Provider') ?? '' }
}

export async function listCases(): Promise<CaseRow[]> {
  const response = await fetch('/api/staff/cases?limit=50', { headers: staffHeaders })
  return (await readJson<{ items: CaseRow[] }>(response)).items
}

export async function caseDetail(caseId: string): Promise<CaseDetail> {
  const response = await fetch(`/api/staff/cases/${caseId}`, { headers: staffHeaders })
  return readJson<CaseDetail>(response)
}

export async function staffAction(
  caseId: string,
  action: 'claim' | 'release' | 'close',
  body: Record<string, unknown> = {},
): Promise<void> {
  const response = await fetch(`/api/staff/cases/${caseId}/${action}`, {
    method: 'POST',
    headers: { ...staffHeaders, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  await readJson<unknown>(response)
}

export function money(minor: number, currency: string): string {
  const amount = (minor / 100).toLocaleString('en-US', { maximumFractionDigits: 2 })
  return currency === 'EGP' ? `${amount} EGP` : `${amount} ${currency}`
}
