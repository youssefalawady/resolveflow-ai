import { normalizeTranscript as norm } from '../voice-lab/metrics'

export type Lang = 'en' | 'ar'
export const demos: Record<string, string> = {
  '4217': 'LATE-DELIVERY',
  '4219': 'DAMAGED-ITEM',
  '0012': 'MISSING-ITEM',
  '5678': 'OUT-OF-WINDOW-REFUND',
  '5821': 'LOW-STOCK-REPLACEMENT',
}
export type Offer = {
  proposal_id: string
  remedy: string
  amount_minor: number
  currency: string
  return_required: boolean
}
export type View = {
  case_id: string
  state: string
  state_version: number
  message: string
  proposals: Offer[]
}
export type Reason = 'requested' | 'recognition_failed_twice' | 'engine'
export type Ownership = 'waiting' | 'human' | 'closed'
export type Turn = { session: string; id: string; lang: Lang; signal: AbortSignal }
export type Ticket = {
  case_id?: string
  reason: Reason
  failures: number
  confirmed_order?: string
  issue?: string
}
export interface Engine {
  propose(t: Turn, text: string): Promise<string | undefined>
  submit(t: Turn, text: string, issue: string): Promise<View>
  command(t: Turn, v: View, kind: 'agree' | 'advance' | 'request_human', offer?: Offer): Promise<View>
  handoff(t: Turn, ticket: Ticket): Promise<void>
  ownership(t: Turn): Promise<Ownership>
}

export class IntakeUnavailable extends Error {}

export function apiEngine(alias: string, agents: boolean): Engine {
  const suffix = demos[alias]
  if (!suffix) throw Error('Unknown demo')
  async function request<T>(t: Turn, path: string, body?: unknown): Promise<T> {
    const response = await fetch('/api/' + path, {
      signal: AbortSignal.any([t.signal, AbortSignal.timeout(15000)]),
      method: body ? 'POST' : 'GET',
      headers: {
        'Content-Type': 'application/json',
        'X-Demo-Customer-Ref': 'CUST-' + suffix,
        'X-Voice-Session': t.session,
        'X-Correlation-ID': t.id,
      },
      body: JSON.stringify(body),
    })
    if (path === 'complaints/intake' && response.status === 503) throw new IntakeUnavailable()
    if (!response.ok) throw Error('API ' + response.status)
    return response.json()
  }
  return {
    async propose(t, text) {
      if (!agents) return undefined
      const { fields } = await request<{ fields: { issue_type?: string; human_requested: boolean } }>(
        t,
        'complaints/intake',
        { text },
      )
      return fields.human_requested ? 'human' : fields.issue_type
    },
    submit(t, text, issue) {
      const line = ['damaged', 'missing_item', 'wrong_item', 'refund_request', 'undelivered'].includes(
        issue,
      )
      return request<View>(t, 'complaints', {
        order_number: 'ORD-' + suffix,
        order_confirmed: true,
        issue_type: issue,
        language: t.lang,
        text,
        ...(line ? { line_number: alias === '0012' ? 2 : 1, quantity: 1 } : {}),
      })
    },
    command: (t, v, kind, offer) =>
      request<View>(t, 'complaints/' + v.case_id + '/continue', {
        kind,
        expected_version: v.state_version,
        proposal_id: offer?.proposal_id,
      }),
    handoff: (t, ticket) =>
      request<void>(t, 'voice/handoffs', {
        ...ticket,
        session_id: t.session,
        turn_id: t.id,
        language: t.lang,
      }),
    ownership: async (t) =>
      (await request<{ status: Ownership }>(t, 'voice/handoffs/' + t.session)).status,
  }
}

const digits = [
  'zero one two three four five six seven eight nine',
  'صفر واحد اتنين تلاتة أربعة خمسة ستة سبعة تمانية تسعة',
]
export function readDigits(id: string, lang: Lang) {
  const words = digits[Number(lang === 'ar')].split(' ')
  return [...id].map((d) => words[Number(d)]).join('، ')
}
export function numbers(text: string) {
  const words = new Map<string, string>()
  for (const list of [...digits, 'صفر واحد اثنين ثلاثة أربعة خمسة ستة سبعة ثمانية تسعة'])
    norm(list)
      .split(' ')
      .forEach((w, i) => words.set(w, String(i)))
  words.set('اثنان', '2')
  words.set('oh', '0')
  return norm(text)
    .replace(/اربعتلاف متين وسبعتاشر/g, '4217')
    .replace(/four thousand (?:and )?two hundred (?:and )?seventeen/g, '4217')
    .split(' ')
    .map((w) => words.get(w) ?? w)
    .join(' ')
    .replace(/(\d) (?=\d)/g, '$1')
    .split(' ')
    .filter((w) => /^\d{3,16}$/.test(w))
}
export const yes = (s: string) =>
  /^(yes|correct|yes correct|yes thats correct|confirmed|نعم|ايوه|ايوا|صح|تمام|موافق)$/.test(norm(s))
export const no = (s: string) => /^(no|incorrect|wrong|لا|غلط|مش صح)$/.test(norm(s))
export const human = (s: string) =>
  /\b(human|employee|representative|real person|agent)\b|موظف|خدمه العملاء|بشري/.test(norm(s))
export function issueOf(s: string) {
  const n = norm(s)
  if (/late|delay|تاخر|متاخر|اتاخرت/.test(n)) return 'late'
  if (/damag|broken|مكسور|تالف/.test(n)) return 'damaged'
  if (/missing|ناقص/.test(n)) return 'missing_item'
  if (/wrong|غلط/.test(n)) return 'wrong_item'
  if (/arriv|deliver|موصل|لم يصل/.test(n)) return 'undelivered'
  if (/refund|استرداد|فلوس/.test(n)) return 'refund_request'
}
export const labels: Record<string, [string, string]> = {
  late: ['late delivery', 'تأخر التوصيل'],
  damaged: ['damaged item', 'منتج تالف'],
  missing_item: ['missing item', 'منتج ناقص'],
  wrong_item: ['wrong item', 'منتج غلط'],
  undelivered: ['undelivered order', 'طلب لم يصل'],
  refund_request: ['refund request', 'طلب استرداد'],
  refund: ['refund', 'استرداد المبلغ'],
  replacement: ['replacement', 'استبدال'],
  delivery_fee_refund: ['delivery fee refund', 'استرداد رسوم التوصيل'],
  status_update: ['status update', 'تحديث الحالة'],
}
