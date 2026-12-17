import { afterEach, expect, it, vi } from 'vitest'
import { Call } from './session'
import { apiEngine, numbers, readDigits, yes, type Engine, type View } from './engine'
import { Detector, type Events, type Input, type Output } from './media'

it('keeps Arabic confirmation local after disabled hosted intake and never retries submission', async () => {
  const network = vi.fn().mockResolvedValue({ ok: false, status: 503 })
  vi.stubGlobal('fetch', network)
  const call = new Call('ar', '4217', apiEngine('4217', true), null, null, vi.fn())
  await call.start(true)
  await call.receive('الأوردر أربعة اتنين واحد سبعة اتأخر')
  expect(call.state).toBe('AWAITING_CONFIRMATION')
  expect(call.localIntake).toBe(true)
  expect(call.candidate).toBe('4217')
  expect(network).toHaveBeenCalledOnce()
  expect(network.mock.calls[0][0]).toBe('/api/complaints/intake')
  await call.receive('أيوه')
  expect(network.mock.calls[1][0]).toBe('/api/complaints')
  expect(network).toHaveBeenCalledTimes(2)
  expect(call.state).toBe('ERROR')
})

const offer = {
  proposal_id: 'p',
  remedy: 'delivery_fee_refund',
  amount_minor: 5000,
  currency: 'EGP',
  return_required: false,
}
const view: View = {
  case_id: 'case',
  state: 'AWAITING_AGREEMENT',
  state_version: 3,
  message: 'Done',
  proposals: [offer],
}
function setup(input: Input | null = null, output: Output | null = null, lang: 'ar' | 'en' = 'en') {
  const engine: Engine = {
    propose: vi.fn(async () => undefined),
    submit: vi.fn(async () => view),
    command: vi.fn(async (_t, _v, kind) => ({
      ...view,
      state: kind === 'agree' ? 'EXECUTE' : kind === 'advance' ? 'RESOLVED' : 'ESCALATED',
    })),
    handoff: vi.fn(async () => undefined),
    ownership: vi.fn(async () => 'waiting' as const),
  }
  const call = new Call(lang, '4217', engine, input, output, vi.fn())
  return { call, engine }
}
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
function mic() {
  let events: Events
  const input: Input = {
    open: vi.fn(async (e) => {
      events = e
    }),
    close: vi.fn(),
  }
  return { input, events: () => events }
}
it('requires consent, prevents restart and releases the microphone', async () => {
  const { input } = mic()
  const { call } = setup(input)
  await expect(call.start(false)).rejects.toThrow()
  await call.start(true)
  await expect(call.start(true)).rejects.toThrow()
  expect(call.mic).toBe(true)
  call.stop()
  call.stop()
  expect(input.close).toHaveBeenCalledOnce()
  expect(call.state).toBe('COMPLETED')
})
it('stops on denied permission', async () => {
  const { call } = setup({
    open: async () => {
      throw new DOMException('', 'NotAllowedError')
    },
    close: vi.fn(),
  })
  await call.start(true)
  expect(call.state).toBe('ERROR')
  expect(call.failures).toBe(0)
})
it.each(['zero zero one two', '٠٠١٢', 'صفر zero واحد اتنين'])('preserves leading zeroes %s', (s) =>
  expect(numbers(s)).toEqual(['0012']),
)
it.each(['٤٢١٧', 'أربعة اثنين واحد سبعة', 'four two واحد seven', 'أربعتلاف متين وسبعتاشر'])(
  'reads back %s',
  (s) => {
    expect(numbers(s)).toEqual(['4217'])
    expect(numbers(readDigits('4217', 'ar'))).toEqual(['4217'])
  },
)
it.each(['maybe yes', 'yes but no', 'ايوه بس مش متأكد', 'yes 4217'])('rejects ambiguous %s', (s) =>
  expect(yes(s)).toBe(false),
)
it.each([
  'My order 4217 is late',
  'الأوردر بتاعي اتأخر ٤٢١٧',
  'تأخر الطلب ٤٢١٧',
  'الأوردر ٤٢١٧ اتأخر I need a refund',
])('separates order and action consent %s', async (text) => {
  const { call, engine } = setup(null, null, 'ar')
  await call.start(true)
  await call.receive(text, 'a')
  await call.receive(text, 'a')
  expect(call.history).toHaveLength(2)
  expect(engine.submit).not.toHaveBeenCalled()
  await call.receive('أيوه')
  expect(engine.submit).toHaveBeenCalledWith(expect.anything(), text, 'late')
  expect(engine.command).not.toHaveBeenCalled()
  await call.receive('نعم')
  expect(engine.command).toHaveBeenCalledTimes(2)
  expect(call.state).toBe('COMPLETED')
})
it('handles missing number, rejection, multiple corrections and ambiguity', async () => {
  const { call, engine } = setup()
  await call.start(true)
  for (const s of ['late delivery', '4219', 'no', '0012', 'لا ٤٢١٧', 'possibly']) await call.receive(s)
  expect(engine.submit).not.toHaveBeenCalled()
  await call.receive('yes')
  expect(call.confirmed).toBe('4217')
  expect(call.failures).toBe(0)
  expect(call.metrics.at(-1)?.correction).toBe('confirmed')
  call.stop()
})
it('never submits a different demo identity', async () => {
  const { call, engine } = setup()
  await call.start(true)
  await call.receive('late 4219')
  await call.receive('yes')
  expect(engine.submit).not.toHaveBeenCalled()
  call.stop()
})
it('resets failures after recognition and escalates twice in a row', async () => {
  const { call, engine } = setup()
  await call.start(true)
  await call.receive('')
  expect(call.failures).toBe(1)
  await call.receive('late 4217')
  expect(call.failures).toBe(0)
  await call.receive('maybe')
  await call.receive('')
  expect(engine.handoff).toHaveBeenCalledWith(
    expect.anything(),
    expect.objectContaining({ reason: 'recognition_failed_twice', failures: 2 }),
  )
  expect(call.handoff).toBe('waiting')
  call.stop()
})
it.each(['connect me to an employee', 'عايز أكلم موظف', 'ممكن تحولني لخدمة العملاء؟'])(
  'freezes on human claim %s',
  async (s) => {
    const { call, engine } = setup()
    engine.ownership = async () => 'human'
    await call.start(true)
    await call.receive(s)
    expect(call.state).toBe('HUMAN_CONTROLLED')
    await call.receive('4217 late')
    expect(engine.propose).not.toHaveBeenCalled()
  },
)
it('distinguishes a failed handoff', async () => {
  const { call, engine } = setup()
  engine.handoff = async () => {
    throw Error()
  }
  await call.start(true)
  await call.askHuman()
  expect(call.handoff).toBe('failed')
})
it('escalates an existing case before notifying staff', async () => {
  const { call, engine } = setup()
  await call.start(true)
  await call.receive('late 4217')
  await call.receive('yes')
  await call.askHuman()
  expect(engine.command).toHaveBeenCalledWith(expect.anything(), view, 'request_human')
  expect(engine.handoff).toHaveBeenCalledWith(
    expect.anything(),
    expect.objectContaining({ case_id: 'case' }),
  )
  call.stop()
})
it('detects sustained voice, rejects a click and ends on silence', () => {
  const vad = new Detector()
  expect(vad.push(new Float32Array(128).fill(0.1))).toBeUndefined()
  vad.push(new Float32Array(2000))
  expect(vad.push(new Float32Array(1600).fill(0.1))).toBe('start')
  expect(vad.push(new Float32Array(10240))).toBe('end')
})
it('cancels synthesis on voice onset, accepts a correction and suppresses stale completion', async () => {
  const { input, events } = mic()
  let finish!: () => void
  let old!: AbortSignal
  const output: Output = {
    play: vi.fn(
      (_s, _l, signal, audio, start) =>
        new Promise<void>((resolve) => {
          old = signal
          finish = resolve
          audio()
          start()
        }),
    ),
  }
  const { call } = setup(input, output)
  await call.start(true)
  events().onset(1)
  events().partial('late')
  expect(call.partial).toBe('late')
  events().end(2)
  events().final('1', 'late 4219')
  await vi.waitFor(() => expect(call.state).toBe('SPEAKING'))
  const stale = finish
  events().onset(3)
  expect(old.aborted).toBe(true)
  stale()
  events().end(4)
  events().final('2', 'no 4217')
  events().final('2', 'no 4217')
  await vi.waitFor(() => expect(call.candidate).toBe('4217'))
  expect(call.metrics[1].cancelMs).toBeDefined()
  expect(call.metrics[0].responseMs).toBeDefined()
  expect(call.metrics).toHaveLength(2)
  finish()
  call.stop()
})
it('separates provider disconnection from recognition failures', async () => {
  vi.useFakeTimers()
  const { input, events } = mic()
  const { call } = setup(input)
  await call.start(true)
  await call.receive('')
  events().fault()
  await vi.advanceTimersByTimeAsync(501)
  expect(input.open).toHaveBeenCalledTimes(2)
  expect(call.failures).toBe(1)
  events().fault()
  expect(call.state).toBe('ERROR')
})
it('times out missing finals and suppresses stale events', async () => {
  vi.useFakeTimers()
  const { input, events } = mic()
  const { call } = setup(input)
  await call.start(true)
  const old = events()
  old.onset(1)
  old.end(2)
  await vi.advanceTimersByTimeAsync(7600)
  old.final('a', 'late 4217')
  expect(call.history).toHaveLength(0)
  expect(call.failures).toBe(0)
  call.stop()
})
it('handles silence twice', async () => {
  vi.useFakeTimers()
  const { input } = mic()
  const { call } = setup(input)
  await call.start(true)
  await vi.advanceTimersByTimeAsync(30001)
  expect(call.handoff).toBe('waiting')
  call.stop()
})
it.each(['TimeoutError', 'NetworkError'])('does not repeat a failed submission %s', async (name) => {
  const { call, engine } = setup()
  engine.submit = vi.fn(async () => {
    throw new DOMException('', name)
  })
  await call.start(true)
  await call.receive('late 4217')
  await Promise.all([call.receive('yes'), call.receive('yes')])
  expect(engine.submit).toHaveBeenCalledOnce()
  expect(call.state).toBe('ERROR')
})
it('scores only referenced turns and omits utterances', async () => {
  const { call } = setup()
  await call.start(true)
  await call.receive('late 4217')
  const id = call.metrics[0].id
  expect(call.export().turns[0].wer).toBeUndefined()
  expect(call.export({ [id]: { text: 'late 4217', fields: ['4217'] } }).turns[0]).toMatchObject({
    wer: 0,
    semantic: 1,
  })
  expect(JSON.stringify(call.export())).not.toContain('late 4217')
  call.stop()
})
it('maps the alias to a customer-scoped demo request', async () => {
  const fetcher = vi.fn(async (url: string, init: RequestInit) => ({
    ok:
      url === '/api/complaints' &&
      new Headers(init.headers).get('X-Demo-Customer-Ref') === 'CUST-LATE-DELIVERY',
    json: async () => view,
  }))
  vi.stubGlobal('fetch', fetcher)
  const call = new Call('en', '4217', apiEngine('4217', false), null, null, vi.fn)
  await call.start(true)
  await call.receive('late 4219')
  await call.receive('no 4217')
  await call.receive('yes')
  expect(fetcher).toHaveBeenCalledOnce()
  const [url, init] = fetcher.mock.calls[0]
  expect(url).toBe('/api/complaints')
  expect(JSON.parse(String(init.body))).toMatchObject({
    order_number: 'ORD-LATE-DELIVERY',
    order_confirmed: true,
  })
  call.stop()
})

it('detects quieter speech after a low mic signal', () => {
  const detector = new Detector()
  for (let i = 0; i < 80; i++) detector.push(new Float32Array(128).fill(0.0005))
  expect(detector.active).toBe(false)
  for (let i = 0; i < 10; i++) detector.push(new Float32Array(128).fill(0.009))
  expect(detector.active).toBe(true)
})

it('never sends the next action after the user ends a pending confirmation', async () => {
  let finish!: (value: View) => void
  const { call, engine } = setup()
  engine.command = vi.fn(
    () =>
      new Promise<View>((resolve) => {
        finish = resolve
      }),
  )
  await call.start(true)
  await call.receive('late 4217')
  await call.receive('yes')
  const pending = call.receive('yes')
  call.stop()
  finish({ ...view, state: 'EXECUTE' })
  await pending
  expect(engine.command).toHaveBeenCalledOnce()
  expect(call.state).toBe('COMPLETED')
})

it('times out stalled TTS and retains a readable reply', async () => {
  vi.useFakeTimers()
  const { call } = setup(null, { play: () => new Promise(() => {}) })
  await call.start(true)
  const pending = call.receive('late 4217')
  await vi.advanceTimersByTimeAsync(20001)
  await pending
  expect(call.metrics[0].error).toBe('tts')
  expect(call.state).toBe('AWAITING_CONFIRMATION')
  call.stop()
})
