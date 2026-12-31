// Calls to the ResolveFlow API through the dev server's /api proxy.
// The demo customer and staff id are development identities: the API only accepts them there.

import { language, t } from './language'

export const DEMO_CUSTOMER = 'CUST-DEMO-VOICE'
export const STAFF_ID = 'demo-staff'

export type Profile = { customer_ref: string; name: string }

const PROFILE_KEY = 'resolveflow.account'

export function loadProfile(): Profile | null {
  return readProfiles(PROFILE_KEY)[0] ?? null
}

export function saveProfile(profile: Profile | null): void {
  if (loadProfile()?.customer_ref !== profile?.customer_ref) sessionStorage.removeItem(dialogKey())
  if (profile) localStorage.setItem(PROFILE_KEY, JSON.stringify(profile))
  else localStorage.removeItem(PROFILE_KEY)
}

// Where this browser kept its customers before accounts had passwords.
const OLD_KEYS = ['resolveflow.profile', 'resolveflow.accounts']

/** The customer of this name from before passwords: a new account keeps their orders. */
function oldCustomer(name: string): string | undefined {
  const plain = (text: string) => text.trim().toLowerCase()
  return OLD_KEYS.flatMap(readProfiles).find((old) => plain(old.name) === plain(name))?.customer_ref
}

function readProfiles(key: string): Profile[] {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? '[]') as Profile | Profile[] | null
    return [saved ?? []].flat().filter((profile) => profile.customer_ref && profile.name)
  } catch {
    return []
  }
}

// Each tester is their own demo customer; the shared one is the fallback.
const customerHeaders = {
  get 'X-Demo-Customer-Ref'() {
    return loadProfile()?.customer_ref ?? DEMO_CUSTOMER
  },
}
const staffHeaders = { 'X-Staff-Id': STAFF_ID }

export type Stage = 'identify' | 'verify' | 'intake' | 'confirm' | 'choose' | 'confirm_choice' | 'done'

/** How the voice sounds, for Arabic word forms only; null when unsure. */
export type Voice = 'male' | 'female' | null

export type DialogState = {
  conversation_id?: string
  revision?: number
  stage: Stage
  said: string[]
  fields: Record<string, unknown> | null
  language: 'ar' | 'en' | null
  case_id: string | null
  proposal_id: string | null
  history: string[]
  voice?: Voice
  // On a call: who the caller said they are, and the server-signed token once checked.
  caller_name?: string | null
  caller_order?: string | null
  caller_problem?: string | null
  caller?: string | null
  tries?: number
}

export type CaseSummary = { case_id: string; state: string; state_version: number }

export type IntakeFields = {
  order_number?: string | null
  issue_type?: string | null
  line_number?: number | null
  quantity?: number | null
}

export type DialogReply = {
  handoff_ticket?: string | null
  transcript?: string[]
  trimmed?: boolean
  state: DialogState
  say: string
  case: CaseSummary | null
  intake?: { ready: boolean; fields: IntakeFields | null } | null
}

export type Product = { sku: string; description: string; unit_price_minor: number; available: number }

export type ShopOrder = {
  order_number: string
  status: string
  placed_at: string
  total_minor: number
  currency: string
  delivery: string
  lines: { description: string; quantity: number; delivered_quantity: number; unit_price_minor: number }[]
}

export type Heard = { text: string; language: string; alternatives: string[]; voice?: Voice }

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
  guide?: { problem: string; problem_ar: string; steps: string[]; steps_ar: string[] } | null
  messages?: DeskMessage[]
}

export type DeskMessage = { sequence: number; sender: 'customer' | 'staff'; text: string; at: string }

/** What the customer may know about a complaint that a person took over. */
export type DeskStatus = {
  case_id: string
  state: string
  with_staff: boolean
  closed: boolean
  messages: DeskMessage[]
}

export type MyComplaint = DeskStatus & { order_number: string | null; issue_type: string }

export type QueueItem = {
  case_id: string
  case_number: string
  order_number: string | null
  customer: string
  reason: string | null
  problem: string
  problem_ar: string
  priority: string
  escalated_at: string | null
  claim: Claim
}

export type StockItem = {
  sku: string
  description: string
  unit_price_minor: number
  on_hand: number
  reserved: number
  available: number
}

export type StaffOrder = {
  order_number: string
  customer: string
  currency: string
  lines: { description: string; quantity: number; delivered_quantity: number }[]
  delivery: string | null
  carrier_damage: boolean
  packing_exception: boolean
  paid_minor: number
  refunded_minor: number
  replacements: string[]
}

async function readJson<T>(response: Response): Promise<T> {
  const body = (await response.json().catch(() => ({}))) as { detail?: unknown }
  if (!response.ok) {
    const detail = typeof body.detail === 'string' ? body.detail : `HTTP ${response.status}`
    throw new Error(detail)
  }
  return body as T
}

export function dialogKey() {
  return 'resolveflow.dialog.' + customerHeaders['X-Demo-Customer-Ref']
}

export async function savedDialog(action: 'resume' | 'forget', id: string, call = false) {
  const account = call ? loadProfile()?.customer_ref : customerHeaders['X-Demo-Customer-Ref']
  const response = await fetch('/api/complaints/conversation/' + action, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(account && { 'X-Demo-Customer-Ref': account }) },
    body: JSON.stringify({ conversation_id: id, call, transcript: action === 'resume' }),
  })
  if (response.status === 404 || response.status === 204) return null
  return readJson<DialogReply>(response)
}

export async function converse(
  text: string,
  state: DialogState | null,
  firstId: string,
  alternatives: string[] = [],
  voice: Voice = null,
): Promise<DialogReply> {
  const body: Record<string, unknown> = { text }
  if (state) body.state = { conversation_id: state.conversation_id, revision: state.revision }
  else body.first_id = firstId
  if (alternatives.length) body.alternatives = alternatives.slice(0, 2)
  if (voice) body.voice = voice
  const response = await fetch('/api/complaints/conversation', {
    method: 'POST',
    headers: { 'X-Demo-Customer-Ref': customerHeaders['X-Demo-Customer-Ref'], 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  return readJson<DialogReply>(response)
}

/** Whether the caller is a man or a woman, for how the spoken replies end their words. */
let spokenTo: Voice = null

/** Answer a web call: the assistant's greeting and the state for the first turn. */
export async function startCall(): Promise<DialogReply> {
  spokenTo = null
  return readJson<DialogReply>(await fetch(`/api/calls/start?language=${language()}`, { method: 'POST' }))
}

/** One thing the caller said on a call; the call carries who the caller is. */
export async function callTurn(
  text: string,
  state: DialogState,
  alternatives: string[] = [],
  voice: Voice = null,
): Promise<DialogReply> {
  const body: Record<string, unknown> = { text, state }
  if (alternatives.length) body.alternatives = alternatives.slice(0, 2)
  if (voice) body.voice = voice
  // Signed in to the store: the name and the order are checked against that account.
  const account = loadProfile()?.customer_ref
  const response = await fetch('/api/calls/turn', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(account && { 'X-Demo-Customer-Ref': account }) },
    body: JSON.stringify(body),
  })
  const reply = await readJson<DialogReply>(response)
  spokenTo = (reply.state as { voice?: Voice }).voice ?? null
  return reply
}

export async function hear(wav: Blob): Promise<Heard> {
  const response = await fetch('/api/complaints/speech', {
    method: 'POST',
    headers: { 'X-Demo-Customer-Ref': customerHeaders['X-Demo-Customer-Ref'], 'Content-Type': 'audio/wav' },
    body: wav,
    signal: AbortSignal.timeout(15_000),
  })
  return readJson<Heard>(response)
}

export async function speak(
  text: string,
  language: 'ar' | 'en',
  signal?: AbortSignal,
): Promise<{ audio: Blob; provider: string } | null> {
  const response = await fetch('/api/complaints/speak', {
    method: 'POST',
    headers: { 'X-Demo-Customer-Ref': customerHeaders['X-Demo-Customer-Ref'], 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: text.slice(0, 600), language, voice: spokenTo }),
    signal: signal
      ? AbortSignal.any([signal, AbortSignal.timeout(20_000)])
      : AbortSignal.timeout(20_000),
  })
  if (!response.ok) return null
  return { audio: await response.blob(), provider: response.headers.get('X-Tts-Provider') ?? '' }
}

/** A reply as raw sound that can be played while it is still being made, or null. */
export async function speakLive(
  text: string,
  language: 'ar' | 'en',
  signal?: AbortSignal,
): Promise<{ body: ReadableStream<Uint8Array>; rate: number } | null> {
  const response = await fetch('/api/complaints/speak/live', {
    method: 'POST',
    headers: { 'X-Demo-Customer-Ref': customerHeaders['X-Demo-Customer-Ref'], 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: text.slice(0, 600), language, voice: spokenTo }),
    signal,
  })
  const rate = Number(response.headers.get('X-Audio-Rate'))
  return response.ok && response.body && rate ? { body: response.body, rate } : null
}

export async function recognitionHandoff(
  ticket: string,
  language: 'ar' | 'en',
  state: DialogState | null,
): Promise<{ case_id: string; caller: string }> {
  return readJson(await fetch('/api/calls/recognition-handoff', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ticket, language, caller: state?.caller, case_id: state?.case_id }),
    signal: AbortSignal.timeout(10_000),
  }))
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
  action: 'claim' | 'release' | 'close' | 'message',
  body: Record<string, unknown> = {},
): Promise<void> {
  const response = await fetch(`/api/staff/cases/${caseId}/${action}`, {
    method: 'POST',
    headers: { ...staffHeaders, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  await readJson<unknown>(response)
}

async function staffGet<T>(path: string): Promise<T> {
  return readJson<T>(await fetch(`/api/staff/${path}`, { headers: staffHeaders }))
}

export const staffQueue = async () => (await staffGet<{ items: QueueItem[] }>('queue')).items
export const inventory = () => staffGet<StockItem[]>('inventory')
export const staffOrders = () => staffGet<StaffOrder[]>('orders')

// On a call the customer is whoever the call identified; otherwise it is the store's customer.
function deskHeaders(caller?: string | null): Record<string, string> {
  return caller
    ? { 'X-Caller-Token': caller }
    : { 'X-Demo-Customer-Ref': customerHeaders['X-Demo-Customer-Ref'] }
}

export async function deskStatus(caseId: string, caller?: string | null): Promise<DeskStatus> {
  return readJson<DeskStatus>(
    await fetch(`/api/desk/cases/${caseId}`, { headers: deskHeaders(caller) }),
  )
}

export async function sayToStaff(
  caseId: string,
  text: string,
  caller?: string | null,
): Promise<DeskStatus> {
  const response = await fetch(`/api/desk/cases/${caseId}/messages`, {
    method: 'POST',
    headers: { ...deskHeaders(caller), 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: text.slice(0, 1000) }),
  })
  return readJson<DeskStatus>(response)
}

export async function myComplaints(): Promise<MyComplaint[]> {
  return readJson<MyComplaint[]>(await fetch('/api/desk/cases', { headers: deskHeaders() }))
}

/** The products picked so far, and how many of each. */
export type Cart = Record<string, number>

const CART_KEY = 'resolveflow.cart'

export function loadCart(): Cart {
  try {
    return (JSON.parse(localStorage.getItem(CART_KEY) ?? '{}') as Cart | null) ?? {}
  } catch {
    return {}
  }
}

export const saveCart = (cart: Cart) => localStorage.setItem(CART_KEY, JSON.stringify(cart))

const SCENARIO_KEY = 'resolveflow.scenario'

/** What will happen to the next order placed in the store: a demo setting of the staff page. */
export const loadScenario = () => localStorage.getItem(SCENARIO_KEY) ?? 'damaged'
export const saveScenario = (scenario: string) => localStorage.setItem(SCENARIO_KEY, scenario)

export function money(minor: number, currency: string): string {
  const amount = (minor / 100).toLocaleString('en-US', { maximumFractionDigits: 2 })
  return `${amount} ${currency === 'EGP' ? t('EGP', 'جنيه') : currency}`
}

async function account(path: string, body: Record<string, unknown>): Promise<Profile> {
  const response = await fetch(`/api/demo/${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  return readJson<Profile>(response)
}

export const signIn = (name: string, password: string) => account('login', { name, password })

/** What Mostafa asks on a call to know it is the owner of the account. */
export type Owner = { mobile: string }

export const createAccount = (name: string, password: string, owner: Owner) =>
  account('accounts', { name, password, ...owner, language: language(), claim: oldCustomer(name) })

/** Whether the account has what Mostafa asks its owner on a call; the answers never come back. */
export async function ownerDetailsSaved(): Promise<boolean> {
  return (await readJson<{ saved: boolean }>(await fetch('/api/demo/owner-details', { headers: customerHeaders }))).saved
}

export async function saveOwnerDetails(owner: Owner): Promise<void> {
  await readJson(
    await fetch('/api/demo/owner-details', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', 'X-Demo-Customer-Ref': customerHeaders['X-Demo-Customer-Ref'] },
      body: JSON.stringify(owner),
    }),
  )
}

export async function catalog(): Promise<Product[]> {
  return readJson<Product[]>(await fetch('/api/demo/catalog'))
}

export async function scenarios(): Promise<Record<string, string>> {
  return readJson<Record<string, string>>(await fetch('/api/demo/scenarios'))
}

export async function myOrders(): Promise<ShopOrder[]> {
  const response = await fetch('/api/demo/orders', {
    headers: { 'X-Demo-Customer-Ref': customerHeaders['X-Demo-Customer-Ref'] },
  })
  return readJson<ShopOrder[]>(response)
}

export async function placeOrder(cart: Cart, scenario: string): Promise<ShopOrder> {
  const response = await fetch('/api/demo/orders', {
    method: 'POST',
    headers: {
      'X-Demo-Customer-Ref': customerHeaders['X-Demo-Customer-Ref'],
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      items: Object.entries(cart).map(([sku, quantity]) => ({ sku, quantity })),
      scenario,
    }),
  })
  return readJson<ShopOrder>(response)
}
