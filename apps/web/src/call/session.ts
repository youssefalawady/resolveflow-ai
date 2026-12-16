import { human, IntakeUnavailable, issueOf, labels, no, numbers, readDigits, yes } from './engine'
import type { Engine, Lang, Offer, Reason, Turn, View } from './engine'
import type { Input, Output } from './media'
import { semanticFieldAccuracy, wordErrorRate } from '../voice-lab/metrics'

export type State =
  | 'IDLE'
  | 'CONNECTING'
  | 'LISTENING'
  | 'TRANSCRIBING'
  | 'PROCESSING'
  | 'AWAITING_CONFIRMATION'
  | 'SPEAKING'
  | 'INTERRUPTED'
  | 'RETRYING'
  | 'ESCALATING'
  | 'HUMAN_CONTROLLED'
  | 'COMPLETED'
  | 'ERROR'
type Metric = {
  id: string
  caseId?: string
  speechStart?: number
  speechEnd?: number
  partialMs?: number
  finalMs?: number
  endpointMs?: number
  engineMs?: number
  firstAudioMs?: number
  playbackMs?: number
  responseMs?: number
  detectionMs?: number
  cancelMs?: number
  failures: number
  confirmation?: string
  correction?: string
  reason?: Reason
  handoff?: string
  error?: string
  wer?: number
  semantic?: number
  playback?: string
}
type Stage = 'issue' | 'number' | 'order' | 'offer' | 'done'
export class Call {
  readonly session = crypto.randomUUID()
  readonly metrics: Metric[] = []
  readonly history: { speaker: 'customer' | 'assistant'; text: string }[] = []
  private readonly seen = new Set<string>()
  private readonly lifetime = new AbortController()
  private readonly transcripts = new Map<string, string>()
  private playback?: AbortController
  private timer?: number
  private poll?: number
  private generation = 0
  private reconnects = 0
  private current?: Metric
  private complaint = ''
  private issue = ''
  private offer?: Offer
  private correcting = false
  private pendingHuman = false
  private busy = false
  private stage: Stage = 'issue'
  private stopped = false
  private blocked = false
  state: State = 'IDLE'
  partial = ''
  candidate = ''
  confirmed = ''
  failures = 0
  view?: View
  error = ''
  localIntake = false
  mic = false
  level = 0
  handoff = ''
  constructor(
    readonly lang: Lang,
    readonly alias: string,
    private engine: Engine,
    private input: Input | null,
    private output: Output | null,
    private update: () => void,
  ) {}
  private say(en: string, ar: string) {
    return this.lang === 'ar' ? ar : en
  }
  private set(s: State) {
    if (!this.stopped) {
      this.state = s
      this.update()
    }
  }
  private get active() {
    return !this.stopped && !this.blocked
  }
  private get listening() {
    return (
      this.active && !this.busy && !['IDLE', 'CONNECTING', 'PROCESSING', 'ERROR'].includes(this.state)
    )
  }
  private row(): Metric {
    const m: Metric = { id: crypto.randomUUID(), failures: this.failures, caseId: this.view?.case_id }
    this.metrics.push(m)
    return m
  }
  private turn(m: Metric): Turn {
    return { session: this.session, id: m.id, lang: this.lang, signal: this.lifetime.signal }
  }
  private clear() {
    window.clearTimeout(this.timer)
  }
  private cancel() {
    this.clear()
    this.playback?.abort()
    this.playback = undefined
  }
  private release() {
    this.cancel()
    window.clearTimeout(this.poll)
    this.generation++
    this.input?.close()
    this.mic = false
    this.lifetime.abort()
  }
  stop() {
    if (this.stopped) return
    this.stopped = true
    this.release()
    this.state = 'COMPLETED'
    this.update()
  }
  private fail(message: string, m: Metric, code: string) {
    if (this.stopped) return
    m.error = code
    this.error = message
    this.blocked = true
    this.release()
    this.set('ERROR')
  }
  async start(consent: boolean) {
    if (!consent || this.state !== 'IDLE') throw Error('Consent and idle session required')
    await this.connect()
  }
  private async connect() {
    const epoch = ++this.generation
    this.set('CONNECTING')
    if (!this.input) {
      this.listen()
      return
    }
    const valid = () => this.active && epoch === this.generation
    const fault = () => {
      if (!valid()) return
      this.generation++
      this.cancel()
      this.input?.close()
      this.mic = false
      this.current = undefined
      const m = this.row()
      m.error = 'stt'
      if (this.busy || this.reconnects++ >= 1) {
        this.fail(
          this.say(
            'Connection lost. Check case status before retrying.',
            'انقطع الاتصال. راجع حالة الشكوى قبل المحاولة.',
          ),
          m,
          'stt',
        )
        return
      }
      this.set('RETRYING')
      this.timer = window.setTimeout(() => {
        if (this.active) void this.connect()
      }, 500)
    }
    this.timer = window.setTimeout(fault, 12000)
    try {
      await this.input.open(
        {
          level: (value) => {
            if (valid()) {
              this.level = value
              this.update()
            }
          },
          onset: (at) => {
            if (!valid() || !this.listening) return
            const m = (this.current = this.row())
            m.speechStart = at
            m.detectionMs = performance.now() - at
            if (this.playback) {
              const before = performance.now()
              this.cancel()
              m.cancelMs = performance.now() - before
              this.set('INTERRUPTED')
            }
            this.clear()
            this.timer = window.setTimeout(fault, 22000)
            this.set('TRANSCRIBING')
          },
          end: (at) => {
            if (valid() && this.current) {
              this.current.speechEnd = at
              this.clear()
              this.timer = window.setTimeout(fault, 7000)
            }
          },
          partial: (text) => {
            if (!valid() || !this.current) return
            this.current.partialMs ??=
              performance.now() - (this.current.speechStart ?? performance.now())
            this.partial = text
            this.update()
          },
          final: (id, text) => {
            if (valid() && this.current) void this.receive(text, id)
          },
          fault,
        },
        this.lifetime.signal,
      )
      if (valid()) {
        this.mic = true
        this.listen()
      }
    } catch (e) {
      if (!valid()) return
      if (e instanceof DOMException && e.name === 'NotAllowedError')
        this.fail(
          this.say('Microphone permission denied.', 'لم يتم السماح بالميكروفون.'),
          this.row(),
          'permission',
        )
      else fault()
    }
  }
  private listen() {
    if (!this.active) return
    this.clear()
    this.set(
      this.stage === 'order' || this.stage === 'offer'
        ? 'AWAITING_CONFIRMATION'
        : this.failures
          ? 'RETRYING'
          : 'LISTENING',
    )
    if (this.input)
      this.timer = window.setTimeout(() => {
        void this.receive('')
      }, 15000)
  }
  private async speak(text: string, m: Metric) {
    if (this.stopped) return
    this.history.push({ speaker: 'assistant', text })
    this.busy = false
    this.update()
    if (this.output) {
      const op = (this.playback = new AbortController())
      const sent = performance.now()
      this.set(this.blocked ? 'ESCALATING' : 'SPEAKING')
      const timeout = window.setTimeout(() => op.abort(), 20000)
      try {
        await Promise.race([
          this.output.play(
            text,
            this.lang,
            op.signal,
            () => {
              if (!op.signal.aborted) m.firstAudioMs = performance.now() - sent
            },
            () => {
              if (!op.signal.aborted) {
                m.playbackMs = performance.now() - sent
                if (m.speechEnd !== undefined) m.responseMs = performance.now() - m.speechEnd
              }
            },
          ),
          new Promise<never>((_, reject) =>
            op.signal.addEventListener('abort', () => reject(Error()), { once: true }),
          ),
        ])
        m.playback = 'finished'
      } catch {
        if (this.playback !== op) {
          m.playback = 'cancelled'
          return
        }
        m.error = 'tts'
        this.error = this.say('Speech unavailable. Read the reply.', 'الصوت غير متاح. اقرأ الرد.')
      } finally {
        window.clearTimeout(timeout)
      }
      if (this.playback !== op) return
      this.playback = undefined
    }
    if (this.stage === 'done') this.stop()
    else if (this.active) this.listen()
  }
  private async timed<T>(m: Metric, request: () => Promise<T>) {
    const start = performance.now()
    try {
      const result = await request()
      this.lifetime.signal.throwIfAborted()
      return result
    } finally {
      m.engineMs = (m.engineMs ?? 0) + performance.now() - start
    }
  }
  async askHuman() {
    if (!this.active || this.state === 'IDLE') return
    if (this.busy) {
      this.pendingHuman = true
      return
    }
    await this.escalate(this.row(), 'requested')
  }
  private async escalate(m: Metric, reason: Reason) {
    this.blocked = true
    this.cancel()
    this.generation++
    this.input?.close()
    this.mic = false
    m.reason = reason
    this.handoff = m.handoff = 'requested'
    this.set('ESCALATING')
    const t = this.turn(m)
    try {
      if (this.view && !['RESOLVED', 'ESCALATED'].includes(this.view.state)) {
        const v = this.view
        this.view = await this.timed(m, () => this.engine.command(t, v, 'request_human'))
      }
      await this.timed(m, () =>
        this.engine.handoff(t, {
          case_id: this.view?.state === 'ESCALATED' ? this.view.case_id : undefined,
          confirmed_order: this.confirmed || undefined,
          issue: this.issue || undefined,
          reason,
          failures: this.failures,
        }),
      )
      this.handoff = m.handoff = 'waiting'
      const check = async () => {
        if (this.stopped) return
        try {
          const status = await this.engine.ownership(t)
          if (this.stopped) return
          if (status !== 'waiting') {
            this.handoff = m.handoff = status
            this.release()
            this.set(status === 'human' ? 'HUMAN_CONTROLLED' : 'COMPLETED')
            this.stopped = true
            return
          }
          this.poll = window.setTimeout(check, 1500)
        } catch {
          if (!this.stopped) {
            this.handoff = m.handoff = 'unknown'
            this.fail(this.say('Cannot verify ownership.', 'تعذر التحقق من الاستلام.'), m, 'ownership')
          }
        }
      }
      void check()
      await this.speak(
        this.say('Assistance requested. Waiting for staff.', 'طلبنا مساعدة. في انتظار موظف.'),
        m,
      )
    } catch {
      this.handoff = m.handoff = 'failed'
      this.fail(this.say('Handoff failed. Contact staff.', 'فشل التحويل. تواصل مع الدعم.'), m, 'handoff')
    }
  }
  private retry(m: Metric, message: string) {
    m.failures = ++this.failures
    if (this.failures >= 2) return this.escalate(m, 'recognition_failed_twice')
    return this.speak(message, m)
  }
  private success(m: Metric) {
    this.failures = m.failures = 0
  }
  private async result(v: View, m: Metric) {
    this.view = v
    m.caseId = v.case_id
    if (v.state === 'ESCALATED' || this.pendingHuman)
      return this.escalate(m, this.pendingHuman ? 'requested' : 'engine')
    if (v.state === 'RESOLVED') {
      this.stage = 'done'
      return this.speak(v.message, m)
    }
    if (v.state !== 'AWAITING_AGREEMENT' || !v.proposals.length) return this.escalate(m, 'engine')
    this.stage = 'offer'
    const p = (this.offer = v.proposals[0])
    const label = labels[p.remedy]
    if (!label) return this.escalate(m, 'engine')
    const amount = p.amount_minor ? ' ' + (p.amount_minor / 100).toFixed(2) + ' ' + p.currency : ''
    const terms = p.return_required ? this.say(' Return required.', ' يلزم الإرجاع.') : ''
    return this.speak(
      this.say(
        label[0] + amount + '.' + terms + ' Do you agree?',
        label[1] + amount + '.' + terms + ' موافق؟',
      ),
      m,
    )
  }
  async receive(raw: string, id: string = crypto.randomUUID()) {
    if (!this.listening || this.seen.has(id)) return
    this.seen.add(id)
    this.cancel()
    this.busy = true
    const m = this.current ?? this.row()
    this.current = undefined
    this.partial = ''
    const text = raw.trim()
    if (m.speechStart !== undefined) m.finalMs = performance.now() - m.speechStart
    if (m.speechEnd !== undefined) m.endpointMs = performance.now() - m.speechEnd
    this.transcripts.set(m.id, text)
    if (text) this.history.push({ speaker: 'customer', text })
    this.set('PROCESSING')
    const t = this.turn(m)
    const repeat = this.say('Please repeat that.', 'ممكن تكرر؟')
    const number = this.say('Please say the order digits.', 'قول رقم الطلب رقم رقم.')
    try {
      if (human(text)) return await this.escalate(m, 'requested')
      if (!text) return await this.retry(m, repeat)
      if (this.stage === 'done') {
        this.stop()
        return
      }
      if (this.stage === 'offer' && this.view) {
        const v = this.view
        if (no(text) || numbers(text).length) return await this.escalate(m, 'requested')
        if (!yes(text))
          return await this.retry(m, this.say('Do you agree? Say yes or no.', 'موافق؟ قول نعم أو لا.'))
        this.success(m)
        const agreed = await this.timed(m, () => this.engine.command(t, v, 'agree', this.offer))
        this.view = agreed
        if (agreed.state === 'EXECUTE' && !this.pendingHuman) {
          return await this.result(
            await this.timed(m, () => this.engine.command(t, agreed, 'advance')),
            m,
          )
        }
        return await this.result(agreed, m)
      }
      const ids = numbers(text)
      if (this.stage === 'order' && yes(text)) {
        if (this.candidate !== this.alias) {
          this.candidate = ''
          this.stage = 'number'
          this.correcting = true
          return await this.retry(
            m,
            this.say(
              'That number does not match this demo customer. ' + number,
              'الرقم مش لحساب التجربة. ' + number,
            ),
          )
        }
        this.success(m)
        this.confirmed = this.candidate
        m.confirmation = 'confirmed'
        if (this.correcting) m.correction = 'confirmed'
        const view = await this.timed(m, () => this.engine.submit(t, this.complaint, this.issue))
        return await this.result(view, m)
      }
      if (this.stage === 'order' && no(text)) {
        this.success(m)
        this.candidate = ''
        this.stage = 'number'
        this.correcting = true
        m.confirmation = 'rejected'
        return await this.speak(number, m)
      }
      if (this.stage === 'order' && !ids.length) {
        m.confirmation = 'ambiguous'
        return await this.retry(m, this.say('Please confirm yes or no.', 'أكد بنعم أو لا.'))
      }
      if (!this.issue) {
        let proposed: string | undefined
        if (!this.localIntake) {
          try {
            proposed = await this.timed(m, () => this.engine.propose(t, text))
          } catch (error) {
            if (this.stopped) return
            if (!(error instanceof IntakeUnavailable)) {
              this.fail(
                this.say(
                  'Intake failed before submission. Turn off hosted intake and start again.',
                  'تعذر فهم الطلب قبل إرسال الشكوى. أوقف وكيل الاستقبال السحابي وابدأ من جديد.',
                ),
                m,
                'intake',
              )
              return
            }
            this.localIntake = true
            m.error = 'intake_unavailable'
          }
        }
        if (this.pendingHuman || proposed === 'human') return await this.escalate(m, 'requested')
        this.issue = issueOf(text) ?? proposed ?? ''
        if (!Object.hasOwn(labels, this.issue)) {
          this.issue = ''
          if (ids.length === 1) this.candidate = ids[0]
          return await this.retry(m, this.say('What happened to the order?', 'إيه المشكلة في الطلب؟'))
        }
        this.complaint = text
      }
      if (ids.length > 1) {
        this.candidate = ''
        this.stage = 'number'
        return await this.retry(m, number)
      }
      if (ids.length === 1) {
        if (this.candidate && this.candidate !== ids[0]) this.correcting = true
        this.candidate = ids[0]
        if (this.correcting) m.correction = 'proposed'
      }
      if (!this.candidate) {
        const first = this.stage === 'issue'
        this.stage = 'number'
        if (!first) return await this.retry(m, number)
        this.success(m)
        return await this.speak(number, m)
      }
      this.success(m)
      this.stage = 'order'
      const digits = readDigits(this.candidate, this.lang)
      const label = labels[this.issue]
      const line =
        this.issue === 'late'
          ? ''
          : this.alias === '0012'
            ? this.say(', line two, quantity one', '، البند الثاني، قطعة واحدة')
            : this.say(', line one, quantity one', '، البند الأول، قطعة واحدة')
      return await this.speak(
        this.say(
          'Order ' + digits + ', ' + label[0] + line + '. Correct?',
          'رقم الطلب ' + digits + '، ' + label[1] + line + '، صح؟',
        ),
        m,
      )
    } catch {
      if (!this.stopped)
        this.fail(
          this.say(
            'Request uncertain. Check the case before retrying.',
            'تحقق من حالة الشكوى قبل المحاولة.',
          ),
          m,
          'engine',
        )
    }
  }
  export(references: Record<string, { text?: string; fields?: string[] }> = {}) {
    return {
      schema: 'cp8.v1',
      session: this.session,
      language: this.lang,
      stt: this.input ? 'scribe_v3_live' : 'typed',
      tts: this.output ? 'azure' : 'text',
      timeOrigin: performance.timeOrigin,
      turns: this.metrics.map((m) => {
        const ref = references[m.id],
          text = this.transcripts.get(m.id)
        return {
          ...m,
          wer: ref?.text && text !== undefined ? wordErrorRate(ref.text, text) : undefined,
          semantic:
            ref?.fields?.length && text !== undefined
              ? semanticFieldAccuracy(ref.fields, text)
              : undefined,
        }
      }),
    }
  }
}
