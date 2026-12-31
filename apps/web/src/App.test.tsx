import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from './App'

// A call in the test: the caller says one thing, then the line goes quiet (or, with hold, the
// caller just stays on the line).
const callerSays = vi.hoisted(() => ({ left: 1, hold: false }))
vi.mock('./console/call', () => ({
  ring: async () => undefined,
  openListener: async (recognise: (wav: Blob) => Promise<unknown>) => ({
    next: () =>
      callerSays.left-- > 0
        ? Promise.resolve({ heard: recognise(new Blob(['wav'], { type: 'audio/wav' })) })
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
  if (url === '/api/staff/queue') return json({ items: [] })
  if (url === '/api/desk/cases') return json([])
  if (url === '/api/demo/catalog') return json([{ sku: 'SKU-LAMP', description: 'Desk lamp', unit_price_minor: 60000, available: 4 }, { sku: 'SKU-SPEAKER', description: 'Bluetooth speaker', unit_price_minor: 150000, available: 5 }])
  if (url === '/api/demo/scenarios') return json({ damaged: 'Delivered damaged', late: 'Late' })
  if (url === '/api/demo/login') return json({ customer_ref: 'WEB-ABC', name: 'Mona' })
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
  sessionStorage.clear()
  window.history.pushState(null, '', '/')
})

const DIALOG = { stage: 'identify', said: [], fields: null, language: null, case_id: null, proposal_id: null, history: [] }

function serve(answer: (url: string, init?: RequestInit) => Response | Promise<Response> | null) {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    return (await answer(url, init)) ?? route(url, init)
  })
}

const PASSWORD = 'test-password'

function enter(name: string, password: string) {
  fireEvent.click(screen.getByRole('button', { name: 'تسجيل الدخول' }))
  fireEvent.change(screen.getByLabelText('الاسم'), { target: { value: name } })
  fireEvent.change(screen.getByLabelText('الباسورد'), { target: { value: password } })
  fireEvent.click(screen.getByRole('button', { name: 'دخول' }))
}

function openHelp() {
  fireEvent.click(screen.getByRole('button', { name: 'محتاج مساعدة؟' }))
}

describe('Store', () => {
  it('keeps restored messages and the pointer when reset fails', async () => {
    serve((url) => {
      if (url.endsWith('/resume')) return json({
        state: { ...DIALOG, stage: 'intake', conversation_id: 'saved-id', revision: 22 },
        transcript: ['customer: older message', 'agent: still here'], trimmed: true,
      })
      if (url.endsWith('/forget')) return json({ detail: 'failed' }, 500)
      return null
    })
    render(<App />)
    enter('Mona', PASSWORD)
    await screen.findByText('Mona')
    sessionStorage.setItem('resolveflow.dialog.WEB-ABC', 'saved-id')
    cleanup()
    render(<App />)
    await screen.findByText('Mona')
    openHelp()
    expect(await screen.findByText('older message')).toBeVisible()
    expect(screen.getByText(/بعض الرسائل/)).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'محادثة جديدة' }))
    expect(await screen.findByText(/تعذر حذف/)).toBeVisible()
    expect(sessionStorage.getItem('resolveflow.dialog.WEB-ABC')).toBe('saved-id')
    expect(screen.getByText('older message')).toBeVisible()
  })

  it('restores a tab using only its conversation pointer', async () => {
    serve((url, init) => {
      if (url === '/api/complaints/conversation/resume') {
        expect(JSON.parse(String(init?.body)).conversation_id).toBe('saved-id')
        return json({ state: { ...DIALOG, stage: 'intake', conversation_id: 'saved-id',
          revision: 1, history: ['customer: Mona ORD-12345', 'agent: تمام'] }, say: 'تمام' })
      }
      return null
    })
    render(<App />)
    enter('Mona', PASSWORD)
    await screen.findByText('Mona')
    sessionStorage.setItem('resolveflow.dialog.WEB-ABC', 'saved-id')
    cleanup()
    render(<App />)
    await screen.findByText('Mona')
    openHelp()
    expect(await screen.findByText('Mona ORD-12345')).toBeVisible()
    expect(screen.getByText('تمام')).toBeVisible()
  })

  it('takes an order, then a complaint in the assistant panel, as that customer', async () => {
    const calls: string[] = []
    serve((url, init) => {
      const who = new Headers(init?.headers).get('X-Demo-Customer-Ref') ?? ''
      calls.push(`${init?.method ?? 'GET'} ${url} ${who} ${String(init?.body ?? '')}`)
      return null
    })
    localStorage.setItem('resolveflow.scenario', 'late')
    render(<App />)
    enter('Mona', PASSWORD)
    expect(await screen.findByRole('button', { name: 'خروج' })).toBeVisible()
    expect(screen.getByText('Mona')).toBeVisible()
    fireEvent.click(await screen.findByRole('button', { name: 'ضيف Desk lamp' }))
    fireEvent.click(screen.getByRole('button', { name: 'زوّد Desk lamp' }))
    fireEvent.click(screen.getByRole('button', { name: 'ضيف Bluetooth speaker' }))
    fireEvent.click(screen.getByRole('button', { name: 'السلة 3' }))
    expect(screen.getByText('2,750 جنيه')).toBeVisible() // 2 × 600 + 1500 + 50 delivery
    fireEvent.click(screen.getByRole('button', { name: 'أكّد الأوردر' }))
    expect(await screen.findByText('ORD-55555')).toBeVisible()
    const order = calls.find((c) => c.startsWith('POST /api/demo/orders WEB-ABC'))
    expect(order).toContain('[{"sku":"SKU-LAMP","quantity":2},{"sku":"SKU-SPEAKER","quantity":1}]')
    expect(order).toContain('"scenario":"late"')
    expect(localStorage.getItem('resolveflow.cart')).toBe('{}')

    openHelp()
    fireEvent.click(screen.getByLabelText(/صوت/)) // no audio in tests
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'اللمبة بايظة' } })
    fireEvent.click(screen.getByRole('button', { name: 'إرسال' }))
    expect(await screen.findByText('سجّلنا شكوتك. تحب نرجّعلك 900 جنيه؟')).toBeVisible()
    expect(calls.some((c) => c.startsWith('POST /api/complaints/conversation WEB-ABC'))).toBe(true)
    expect(calls.some((c) => c.includes('/api/staff/'))).toBe(false) // nothing internal is loaded
    expect(screen.queryByText(/AWAITING_AGREEMENT/)).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'اقفل المساعدة' }))
    openHelp()
    expect(screen.getByText('اللمبة بايظة')).toBeVisible() // the chat is kept
  })

  const order = { order_number: 'ORD-1', status: 'DELIVERED', placed_at: '2026-12-11T10:00:00Z', total_minor: 65000, currency: 'EGP', delivery: 'DELIVERED', lines: [] }

  it('opens an account only with its password, and then shows its orders', async () => {
    serve((url, init) => {
      if (url === '/api/demo/login') {
        const { password } = JSON.parse(String(init?.body)) as { password: string }
        return password === PASSWORD ? null : json({ detail: 'Wrong name or password.' }, 401)
      }
      const ref = new Headers(init?.headers).get('X-Demo-Customer-Ref')
      return url === '/api/demo/orders' && ref === 'WEB-ABC' ? json([order]) : null
    })
    render(<App />)
    enter('Mona', 'not-it')
    expect(await screen.findByRole('alert')).toHaveTextContent('الاسم أو الباسورد غلط')
    expect(screen.queryByText('ORD-1')).toBeNull()
    fireEvent.change(screen.getByLabelText('الباسورد'), { target: { value: PASSWORD } })
    fireEvent.click(screen.getByRole('button', { name: 'دخول' }))
    expect(await screen.findByText('ORD-1')).toBeVisible()
    expect(JSON.stringify({ ...localStorage })).not.toContain(PASSWORD)
    fireEvent.click(screen.getByRole('button', { name: 'خروج' }))
    expect(screen.queryByText('ORD-1')).toBeNull()
  })

  it('creates an account that keeps the orders made before passwords', async () => {
    localStorage.setItem('resolveflow.accounts', JSON.stringify([{ customer_ref: 'WEB-OLD', name: 'yehia' }]))
    const sent: Record<string, unknown>[] = []
    serve((url, init) => {
      if (url !== '/api/demo/accounts') return null
      sent.push(JSON.parse(String(init?.body)) as Record<string, unknown>)
      return json({ customer_ref: 'WEB-OLD', name: 'yehia' }, 201)
    })
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'تسجيل الدخول' }))
    fireEvent.click(screen.getByRole('button', { name: 'جديد هنا؟ اعمل حساب' }))
    fireEvent.change(screen.getByLabelText('الاسم'), { target: { value: 'Yehia' } })
    fireEvent.change(screen.getByLabelText('رقم موبايلك'), { target: { value: '01012345678' } })
    fireEvent.change(screen.getByLabelText('الباسورد'), { target: { value: '123' } })
    fireEvent.click(screen.getByRole('button', { name: 'اعمل الحساب' }))
    expect(screen.getByRole('alert')).toHaveTextContent('6')
    expect(sent).toEqual([]) // too short to send
    fireEvent.change(screen.getByLabelText('الباسورد'), { target: { value: PASSWORD } })
    fireEvent.click(screen.getByRole('button', { name: 'اعمل الحساب' }))
    expect(await screen.findByText('yehia')).toBeVisible()
    expect(sent).toEqual([{ name: 'Yehia', password: PASSWORD, mobile: '01012345678', language: 'ar', claim: 'WEB-OLD' }])
  })

  it('switches the whole page to English and remembers it', async () => {
    serve(() => null)
    const { unmount } = render(<App />)
    openHelp()
    fireEvent.click(screen.getByRole('button', { name: 'English' }))
    expect(await screen.findByRole('button', { name: 'Add Desk lamp' })).toBeVisible()
    expect(screen.getByText('600 EGP')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Call Mostafa' })).toBeVisible()
    expect(screen.getByText('Hi, tell me what went wrong with your order.')).toBeVisible()
    expect(document.documentElement.dir).toBe('ltr')
    const arabic = (document.body.textContent ?? '').replace('العربية', '')
    expect(arabic).not.toMatch(/[\u0600-\u06FF]/)
    unmount()
    render(<App />)
    expect(screen.getByRole('button', { name: 'العربية' })).toBeVisible()
  })

  it('opens the sign-in in a window that closes without signing in', () => {
    serve(() => null)
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'تسجيل الدخول' }))
    expect(screen.getByRole('dialog', { name: 'سجّل دخول' })).toBeVisible()
    expect(screen.getByLabelText('الاسم')).toHaveFocus()
    fireEvent.click(screen.getByRole('button', { name: 'اقفل شباك الدخول' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByRole('button', { name: 'تسجيل الدخول' })).toBeVisible()
  })

  it('asks to sign in before ordering', async () => {
    serve(() => null)
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'ضيف Desk lamp' }))
    fireEvent.click(screen.getByRole('button', { name: 'السلة 1' }))
    fireEvent.click(screen.getByRole('button', { name: 'أكّد الأوردر' }))
    expect(screen.getByRole('status')).toHaveTextContent('سجّل دخول الأول')
    expect(screen.getByLabelText('الباسورد')).toBeVisible()
  })

  it('shows how a complaint ended', async () => {
    localStorage.setItem('resolveflow.account', JSON.stringify({ customer_ref: 'WEB-ABC', name: 'Mona' }))
    const message = { sequence: 9, sender: 'staff', text: 'هنبعتلك واحدة جديدة', at: '2026-12-20T10:00:00Z' }
    serve((url) => {
      if (url === '/api/demo/orders') return json([order])
      if (url === '/api/desk/cases')
        return json([{ case_id: 'c-9', state: 'ESCALATED', with_staff: false, closed: true, messages: [message], order_number: 'ORD-1', issue_type: 'damaged' }])
      return null
    })
    render(<App />)
    expect(await screen.findByText('الشكوى: اتقفلت: هنبعتلك واحدة جديدة')).toBeVisible()
  })
})

describe('Calls', () => {
  it('rings the assistant, which checks who is calling before the complaint', async () => {
    callerSays.left = 1
    callerSays.hold = false
    const turns: { state: { stage: string }; voice?: string }[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url.startsWith('/api/calls/start')) {
        return json({ state: { stage: 'identify', said: [], fields: null, language: null, case_id: null, proposal_id: null, history: [] }, say: 'أهلاً بيك، معاك مصطفى المساعد الذكي. ممكن أعرف اسم حضرتك ورقم الأوردر؟' })
      }
      if (url === '/api/complaints/speech') return json({ text: 'أنا منى ورقم الأوردر 55555', language: 'ar', alternatives: [], voice: 'female' })
      if (url === '/api/calls/turn') {
        turns.push(JSON.parse(String(init?.body)))
        return json({ state: { stage: 'intake', said: ['رقم الأوردر ORD-55555'], fields: null, language: 'ar', case_id: null, proposal_id: null, history: [], caller: 'WEB-ABC.sig', caller_order: 'ORD-55555' }, say: 'أهلاً يا منى، لقيت الأوردر رقم ORD-55555. قولّي إيه المشكلة فيه؟' })
      }
      return route(url, init)
    })
    render(<App />)
    openHelp()
    fireEvent.click(screen.getByRole('button', { name: 'اتصل بمصطفى' }))
    expect(await screen.findByText(/معاك مصطفى المساعد الذكي/)).toBeVisible()
    expect(await screen.findByText('أنا منى ورقم الأوردر 55555')).toBeVisible()
    expect(await screen.findByText(/لقيت الأوردر رقم ORD-55555/)).toBeVisible()
    expect(await screen.findByText('المكالمة خلصت')).toBeVisible()
    expect(turns[0].state.stage).toBe('identify')
    expect(turns[0].voice).toBe('female')
  })

  it('rings again after hanging up, and a late reply from the first call stays out', async () => {
    callerSays.left = 1
    callerSays.hold = true
    const identify = { stage: 'identify', said: [], fields: null, language: null, case_id: null, proposal_id: null, history: [] }
    let answerFirstCall: (response: Response) => void = () => undefined
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url.startsWith('/api/calls/start')) return json({ state: identify, say: 'معاك مصطفى المساعد الذكي. ممكن أعرف اسم حضرتك؟' })
      if (url === '/api/complaints/speech') return json({ text: 'أنا عمر', language: 'ar', alternatives: [] })
      if (url === '/api/calls/turn') return new Promise<Response>((resolve) => (answerFirstCall = resolve))
      return route(url, init)
    })
    render(<App />)
    openHelp()
    fireEvent.click(screen.getByRole('button', { name: 'اتصل بمصطفى' }))
    expect(await screen.findByText('أنا عمر')).toBeVisible() // the first call is waiting on its reply
    fireEvent.click(screen.getByRole('button', { name: 'إنهاء المكالمة' }))
    fireEvent.click(await screen.findByRole('button', { name: 'اتصل بمصطفى' }))
    expect(await screen.findByText(/بسمعك/)).toBeVisible() // the second call answers and listens
    answerFirstCall(json({ state: { ...identify, language: 'ar' }, say: 'رد متأخر من المكالمة الأولى' }))
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(screen.queryByText('رد متأخر من المكالمة الأولى')).toBeNull()
    expect(screen.getByText(/بسمعك/)).toBeVisible()
    expect(screen.getByRole('button', { name: 'إنهاء المكالمة' })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'إنهاء المكالمة' }))
  })

  it('keeps the line open when a person takes over, as the caller the call identified', async () => {
    callerSays.left = 2
    callerSays.hold = true
    const texts = ['عايز أكلم موظف', 'أيوه معاك']
    const desk = { case_id: 'c-1', state: 'ESCALATED', with_staff: true, closed: false, messages: [] as object[] }
    const said: string[] = []
    const tokens = new Set<string | null>()
    serve((url, init) => {
      if (url.startsWith('/api/calls/start')) return json({ state: DIALOG, say: 'أهلاً بيك' })
      if (url === '/api/complaints/speech') return json({ text: texts.shift() ?? '', language: 'ar', alternatives: [] })
      if (url === '/api/calls/turn')
        return json({ state: { ...DIALOG, stage: 'done', caller: 'WEB-ABC.sig' }, say: 'حوّلنا شكوتك لموظف', case: { case_id: 'c-1', state: 'ESCALATED', state_version: 3 } })
      if (url.startsWith('/api/desk/cases/c-1')) {
        tokens.add(new Headers(init?.headers).get('X-Caller-Token'))
        if (init?.method === 'POST') said.push((JSON.parse(String(init.body)) as { text: string }).text)
        return json(desk)
      }
      return null
    })
    render(<App />)
    openHelp()
    fireEvent.click(screen.getByRole('button', { name: 'اتصل بمصطفى' }))
    expect(await screen.findByText('حوّلنا شكوتك لموظف')).toBeVisible()
    await waitFor(() => expect(said).toEqual(['أيوه معاك'])) // goes to the person, not the model
    expect(screen.getByRole('button', { name: 'إنهاء المكالمة' })).toBeVisible()
    const at = '2026-12-20T10:00:00Z'
    desk.messages = [{ sequence: 7, sender: 'staff', text: 'معاك آنا من خدمة العملاء', at }]
    expect(await screen.findByText('معاك آنا من خدمة العملاء', {}, { timeout: 4000 })).toBeVisible()
    desk.messages.push({ sequence: 9, sender: 'staff', text: 'حلّيناها', at })
    desk.closed = true
    expect(await screen.findByText('حلّيناها', {}, { timeout: 4000 })).toBeVisible()
    expect(await screen.findByText('المكالمة خلصت')).toBeVisible()
    expect([...tokens]).toEqual(['WEB-ABC.sig'])
  }, 12_000)
})

describe('Staff page', () => {
  it('shows the cases and what the agents are doing', async () => {
    serve(() => null)
    window.history.pushState(null, '', '/staff')
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'All cases' })).toBeVisible()
    expect(await screen.findByText('Delivered with carrier damage.')).toBeVisible()
    expect(screen.getByText('agents 1/2')).toBeVisible()
    expect(screen.getByText(/Working/)).toBeVisible()
    expect(screen.getByText(/900 EGP/)).toBeVisible()
    expect(screen.getByText(/Plan round 0: Order investigator, Warehouse/)).toBeVisible()
  })

  it('explains a problem the assistant could not solve, and lets staff answer and close it', async () => {
    const claim: { claimed_by: string | null; lease_expires_at: null; closed_by: string | null; resolution: string | null } = { claimed_by: null, lease_expires_at: null, closed_by: null, resolution: null }
    const guide = { problem: 'Nothing in the records supports the complaint.', steps: ['Ask the customer for a photo.'], problem_ar: 'مفيش دليل على الشكوى.', steps_ar: ['اطلب صورة من العميل.'] }
    const posts: [string, unknown][] = []
    serve((url, init) => {
      if (url === '/api/staff/queue')
        return json({ items: claim.closed_by ? [] : [{ case_id: 'c-1', case_number: 'CASE-1', order_number: 'ORD-9', customer: 'Mona', reason: 'INSUFFICIENT_EVIDENCE', problem: guide.problem, problem_ar: guide.problem_ar, priority: 'normal', escalated_at: null, claim }] })
      if (url === '/api/staff/cases/c-1')
        return json({ ...CASE, state: 'ESCALATED', reason: 'INSUFFICIENT_EVIDENCE', guide, messages: [], claim })
      if (init?.method === 'POST' && url.startsWith('/api/staff/cases/c-1/')) {
        const action = url.split('/').at(-1)!
        posts.push([action, JSON.parse(String(init.body))])
        if (action === 'claim') claim.claimed_by = 'demo-staff'
        if (action === 'close') Object.assign(claim, { claimed_by: null, closed_by: 'demo-staff', resolution: 'resolved_by_staff' })
        return json(claim)
      }
      return null
    })
    window.history.pushState(null, '', '/staff')
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Needs a person1' }))
    fireEvent.click(await screen.findByRole('button', { name: /Nothing in the records.*Mona ORD-9/ }))
    expect(await screen.findByText('Ask the customer for a photo.')).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'العربية' }))
    expect(screen.getByText('اطلب صورة من العميل.')).toBeVisible()
    expect(screen.getByRole('button', { name: 'استلم الشكوى' })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'English' }))
    fireEvent.click(screen.getByRole('button', { name: 'Take this case' }))
    fireEvent.change(await screen.findByLabelText('Message to the customer'), { target: { value: 'ممكن صورة؟' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    const close = screen.getByRole('button', { name: 'Close case' })
    fireEvent.change(screen.getByLabelText('Staff note'), { target: { value: 'manager agreed' } })
    expect(close).toBeDisabled() // the customer must get an answer
    fireEvent.change(screen.getByLabelText('Final answer'), { target: { value: 'هنبدّلهالك' } })
    fireEvent.click(close)
    expect(await screen.findByText('Closed by demo-staff: Solved by staff')).toBeVisible()
    expect(posts).toEqual([
      ['claim', {}],
      ['message', { text: 'ممكن صورة؟' }],
      ['close', { resolution: 'resolved_by_staff', note: 'manager agreed', customer_message: 'هنبدّلهالك' }],
    ])
  })

  it('shows the stock and the orders, and sets what happens to the next order', async () => {
    serve((url) => {
      if (url === '/api/staff/inventory')
        return json([{ sku: 'SKU-LAMP', description: 'Desk lamp', unit_price_minor: 60000, on_hand: 1, reserved: 1, available: 0 }])
      if (url === '/api/staff/orders')
        return json([{ order_number: 'ORD-7', customer: 'Mona', currency: 'EGP', lines: [{ description: 'Desk lamp', quantity: 2, delivered_quantity: 1 }], delivery: 'DELIVERED', carrier_damage: false, packing_exception: true, paid_minor: 125000, refunded_minor: 60000, replacements: [] }])
      return null
    })
    window.history.pushState(null, '', '/staff')
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Inventory' }))
    expect(await screen.findByText('Out of stock')).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Orders' }))
    expect(await screen.findByText('Desk lamp ×2 (1 delivered)')).toBeVisible()
    expect(screen.getByText('600 EGP')).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Demo settings' }))
    fireEvent.click(await screen.findByLabelText(/Late/))
    expect(localStorage.getItem('resolveflow.scenario')).toBe('late')
  })
})
