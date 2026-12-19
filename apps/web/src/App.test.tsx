import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from './App'

// A call in the test: the caller says one thing, then the line goes quiet (or, with hold, the
// caller just stays on the line).
const callerSays = vi.hoisted(() => ({ left: 1, hold: false }))
vi.mock('./console/call', () => ({
  ring: async () => undefined,
  openListener: async () => ({
    next: () =>
      callerSays.left-- > 0
        ? Promise.resolve(new Blob(['wav'], { type: 'audio/wav' }))
        : callerSays.hold
          ? new Promise<null>(() => undefined)
          : Promise.resolve(null),
    pause: () => undefined,
    resume: () => undefined,
    close: () => undefined,
    level: () => 0.3,
    context: null,
  }),
}))

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const CASE = {
  case_id: 'c-1',
  case_number: 'CASE-123456',
  state: 'AWAITING_AGREEMENT',
  language: 'ar',
  order_number: 'ORD-4572',
  issue_type: 'damaged',
  item: 'Electric kettle (pro)',
  quantity: 1,
  reason: null,
  priority: 'normal',
  handoff_note: null,
  customer: 'Demo customer',
  description: 'الكاتل وصلني مكسور',
  decision: { eligible: true, reason_codes: ['REMEDY_ELIGIBLE'], permitted_remedies: ['refund'] },
  offers: [{ remedy: 'refund', amount_minor: 90000, currency: 'EGP', quantity: 1, destination_masked: 'Visa **** 4417' }],
  agents: [
    { role: 'order_investigator', status: 'done', summary: 'Delivered with carrier damage.', missing_evidence: [], conflicts: [], recommended_remedy: 'refund', failure: null },
    { role: 'warehouse', status: 'planned', summary: null, missing_evidence: [], conflicts: [], recommended_remedy: null, failure: null },
  ],
  reconciliation: null,
  claim: { claimed_by: null, lease_expires_at: null, closed_by: null, resolution: null },
  timeline: [
    { sequence: 1, event_type: 'agent.plan', actor_type: 'agent', actor_id: 'coordinator', occurred_at: '2026-12-17T10:00:00Z', detail: { round: 0, roles: ['order_investigator', 'warehouse'], reason: 'Check delivery.' } },
  ],
}

function route(url: string, init?: RequestInit): Response {
  if (url.startsWith('/api/health')) return json({ status: 'ok' })
  if (url.startsWith('/api/staff/cases?')) {
    return json({ items: [{ ...CASE, created_at: '2026-12-17T10:00:00Z', updated_at: '2026-12-17T10:00:00Z', agents_done: 1, agents_planned: 2 }] })
  }
  if (url.startsWith('/api/staff/cases/')) return json(CASE)
  if (url === '/api/demo/catalog') return json([{ sku: 'SKU-LAMP', description: 'Desk lamp', unit_price_minor: 60000, available: 4 }])
  if (url === '/api/demo/scenarios') return json({ damaged: 'Delivered damaged', late: 'Late' })
  if (url === '/api/demo/customers') return json({ customer_ref: 'WEB-ABC', name: 'Mona' }, 201)
  if (url === '/api/demo/orders' && init?.method === 'POST') {
    return json({ order_number: 'ORD-55555', status: 'DELIVERED', placed_at: '2026-12-11T10:00:00Z', total_minor: 65000, currency: 'EGP', delivery: 'DELIVERED', lines: [{ description: 'Desk lamp', quantity: 1, delivered_quantity: 1, unit_price_minor: 60000 }] }, 201)
  }
  if (url === '/api/demo/orders') return json([])
  if (url === '/api/complaints/conversation') {
    const body = JSON.parse(String(init?.body)) as { text: string }
    return json({
      state: { stage: 'choose', said: [body.text], fields: null, language: 'ar', case_id: 'c-1', proposal_id: null, history: [] },
      say: 'سجّلنا شكوتك. تحب نرجّعلك 900 جنيه؟',
      case: { case_id: 'c-1', state: 'AWAITING_AGREEMENT', state_version: 5 },
    })
  }
  return json({ detail: 'not found' }, 404)
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  localStorage.clear()
  window.history.pushState(null, '', '/')
})

describe('App', () => {
  it('runs a conversation and shows the case it opened with its agents', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) =>
      route(String(input), init),
    )
    render(<App />)
    expect(screen.getByText(/قولّي إيه المشكلة/)).toBeVisible()
    fireEvent.click(screen.getByLabelText(/صوت/)) // no audio in tests
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'الكاتل وصلني مكسور' } })
    fireEvent.click(screen.getByRole('button', { name: 'إرسال' }))
    expect(await screen.findByText('سجّلنا شكوتك. تحب نرجّعلك 900 جنيه؟')).toBeVisible()
    expect(await screen.findByText('Delivered with carrier damage.')).toBeVisible()
    expect(screen.getByText(/working/)).toBeVisible()
    expect(screen.getByText(/900 EGP/)).toBeVisible()
    expect(screen.getByText(/Plan round 0: order_investigator, warehouse/)).toBeVisible()
  })

  it('lists every case on the operations page', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) =>
      route(String(input), init),
    )
    window.history.pushState(null, '', '/cases')
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'All cases' })).toBeVisible()
    await waitFor(() => expect(screen.getAllByText('ORD-4572').length).toBeGreaterThan(0))
    expect(screen.getByText('agents 1/2')).toBeVisible()
  })

  it('makes a tester and an order, shows agents in the chat, and keeps it across pages', async () => {
    const withFinding = {
      ...CASE,
      timeline: [
        ...CASE.timeline,
        { sequence: 2, event_type: 'agent.finding', actor_type: 'agent', actor_id: 'warehouse', occurred_at: '2026-12-17T10:00:05Z', detail: { summary: 'No lamp in stock.' } },
      ],
    }
    const calls: string[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      calls.push(`${init?.method ?? 'GET'} ${url} ${new Headers(init?.headers).get('X-Demo-Customer-Ref') ?? ''}`)
      return url.startsWith('/api/staff/cases/') ? json(withFinding) : route(url, init)
    })
    render(<App />)
    fireEvent.click(screen.getByLabelText(/صوت/))
    fireEvent.change(screen.getByLabelText('Your name'), { target: { value: 'Mona' } })
    fireEvent.click(screen.getByRole('button', { name: 'ابدأ' }))
    fireEvent.click(await screen.findByRole('button', { name: '+ أوردر جديد' }))
    await screen.findByRole('option', { name: /Desk lamp/ })
    fireEvent.click(screen.getByRole('button', { name: 'اطلب' }))
    expect(await screen.findByText('ORD-55555')).toBeVisible()
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'اللمبة بايظة' } })
    fireEvent.click(screen.getByRole('button', { name: 'إرسال' }))
    expect(await screen.findByText(/🏬 Warehouse ✓ No lamp in stock./)).toBeVisible()
    expect(calls.some((c) => c.startsWith('POST /api/complaints/conversation WEB-ABC'))).toBe(true)
    fireEvent.click(screen.getByRole('link', { name: 'Cases & agents' }))
    fireEvent.click(screen.getByRole('link', { name: 'Live demo' }))
    expect(screen.getByText('اللمبة بايظة')).toBeVisible()
  })

  it('rings the assistant, which checks who is calling before the complaint', async () => {
    callerSays.left = 1
    callerSays.hold = false
    const turns: { state: { stage: string } }[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url === '/api/calls/start') {
        return json({ state: { stage: 'identify', said: [], fields: null, language: null, case_id: null, proposal_id: null, history: [] }, say: 'أهلاً بيك، معاك مصطفى المساعد الذكي. ممكن أعرف اسم حضرتك ورقم الأوردر؟' })
      }
      if (url === '/api/complaints/speech') return json({ text: 'أنا منى ورقم الأوردر 55555', language: 'ar', alternatives: [] })
      if (url === '/api/calls/turn') {
        turns.push(JSON.parse(String(init?.body)))
        return json({ state: { stage: 'intake', said: ['رقم الأوردر ORD-55555'], fields: null, language: 'ar', case_id: null, proposal_id: null, history: [], caller: 'WEB-ABC.sig', caller_order: 'ORD-55555' }, say: 'أهلاً يا منى، لقيت الأوردر رقم ORD-55555. قولّي إيه المشكلة فيه؟' })
      }
      return route(url, init)
    })
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: '📞 اتصل بمصطفى' }))
    expect(await screen.findByText(/معاك مصطفى المساعد الذكي/)).toBeVisible()
    expect(await screen.findByText('أنا منى ورقم الأوردر 55555')).toBeVisible()
    expect(await screen.findByText(/caller verified/)).toBeVisible()
    expect(await screen.findByText(/لقيت الأوردر رقم ORD-55555/)).toBeVisible()
    expect(await screen.findByText('📴 المكالمة خلصت')).toBeVisible()
    expect(turns[0].state.stage).toBe('identify')
  })

  it('rings again after hanging up, and a late reply from the first call stays out', async () => {
    callerSays.left = 1
    callerSays.hold = true
    const identify = { stage: 'identify', said: [], fields: null, language: null, case_id: null, proposal_id: null, history: [] }
    let answerFirstCall: (response: Response) => void = () => undefined
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url === '/api/calls/start') return json({ state: identify, say: 'معاك مصطفى المساعد الذكي. ممكن أعرف اسم حضرتك؟' })
      if (url === '/api/complaints/speech') return json({ text: 'أنا عمر', language: 'ar', alternatives: [] })
      if (url === '/api/calls/turn') return new Promise<Response>((resolve) => (answerFirstCall = resolve))
      return route(url, init)
    })
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: '📞 اتصل بمصطفى' }))
    expect(await screen.findByText('أنا عمر')).toBeVisible() // the first call is waiting on its reply
    fireEvent.click(screen.getByRole('button', { name: '📴 إنهاء المكالمة' }))
    fireEvent.click(await screen.findByRole('button', { name: '📞 اتصل بمصطفى' }))
    expect(await screen.findByText(/بسمعك/)).toBeVisible() // the second call answers and listens
    answerFirstCall(json({ state: { ...identify, language: 'ar' }, say: 'رد متأخر من المكالمة الأولى' }))
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(screen.queryByText('رد متأخر من المكالمة الأولى')).toBeNull()
    expect(screen.getByText(/بسمعك/)).toBeVisible()
    expect(screen.getByRole('button', { name: '📴 إنهاء المكالمة' })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: '📴 إنهاء المكالمة' }))
  })
})
