import { useEffect, useRef, useState } from 'react'

import { caseDetail, converse, hear, money, speak, type DialogState, type TimelineEntry } from './api'
import { Shop } from './Shop'
import { record, type Recording } from './recorder'

type Line = { who: 'customer' | 'agent' | 'error' | 'activity'; text: string; meta?: string }

const GREETING = 'أهلاً بيك! قولّي إيه المشكلة في الأوردر بتاعك.\nHi! Tell me what went wrong with your order.'

const STAGES: Record<string, string> = {
  intake: 'فهم الشكوى',
  confirm: 'تأكيد',
  choose: 'اختيار الحل',
  confirm_choice: 'تأكيد الحل',
  done: 'خلصت',
}

const WHO: Record<string, string> = {
  coordinator: '🧭 Coordinator',
  order_investigator: '📦 Order investigator',
  warehouse: '🏬 Warehouse',
  finance: '💳 Finance',
  policy_checker: '📜 Policy checker',
  escalation: '🙋 Escalation',
  reconciler: '⚖️ Reconciler',
}

/** One chat line for a case event worth showing the audience; null for the rest. */
function activity(entry: TimelineEntry): string | null {
  const d = entry.detail as Record<string, unknown>
  switch (entry.event_type) {
    case 'case.policy_evaluated':
      return `📐 Policy (code): ${d.eligible ? 'eligible' : 'not eligible'} · ${((d.reason_codes as string[]) ?? []).join(', ')}`
    case 'case.proposals':
      return `🧾 Offers: ${((d.proposals as { remedy: string; amount_minor: number; currency: string }[]) ?? [])
        .map((x) => `${x.remedy}${x.amount_minor ? ` ${money(x.amount_minor, x.currency)}` : ''}`)
        .join(' · ')}`
    case 'agent.plan':
      return `${WHO.coordinator}: sends ${((d.roles as string[]) ?? []).map((r) => WHO[r] ?? r).join(', ')} to investigate`
    case 'agent.finding':
      return `${WHO[entry.actor_id] ?? entry.actor_id} ✓ ${String(d.summary ?? '')}`
    case 'agent.role_failed':
      return `${WHO[String(d.role)] ?? String(d.role)} ✕ failed`
    case 'agent.reconciled':
      return d.escalate
        ? `${WHO.reconciler}: findings conflict → escalate (${d.reason})`
        : `${WHO.reconciler}: findings agree, no escalation`
    case 'case.transitioned':
      return d.to === 'ESCALATED' || d.to === 'RESOLVED' || d.to === 'EXECUTE'
        ? `🔁 Case ${d.from} → ${d.to}`
        : null
    default:
      if (entry.event_type === 'action.succeeded')
        return `🏦 Departments: ${d.action_type} done (attempt ${d.attempt_no ?? 1})`
      if (entry.event_type === 'action.failed') return `🏦 Departments: ${d.action_type} failed`
      return null
  }
}

export function Conversation({ onCase }: { onCase: (caseId: string) => void }) {
  const [lines, setLines] = useState<Line[]>([{ who: 'agent', text: GREETING }])
  const [state, setState] = useState<DialogState | null>(null)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [voiceOn, setVoiceOn] = useState(true)
  const [voice, setVoice] = useState('')
  const recording = useRef<Recording | null>(null)
  const player = useRef<HTMLAudioElement | null>(null)
  const bottom = useRef<HTMLDivElement | null>(null)
  const shown = useRef<Set<number>>(new Set())
  const caseId = state?.case_id ?? null

  // Follow the case: every agent step and workflow step appears in the chat as it happens.
  useEffect(() => {
    if (!caseId) return
    let alive = true
    const tick = () =>
      caseDetail(caseId)
        .then((detail) => {
          if (!alive) return
          const fresh: Line[] = []
          for (const entry of detail.timeline) {
            if (shown.current.has(entry.sequence)) continue
            shown.current.add(entry.sequence)
            const text = activity(entry)
            if (text) fresh.push({ who: 'activity', text })
          }
          if (fresh.length) setLines((all) => [...all, ...fresh])
        })
        .catch(() => undefined)
    void tick()
    const timer = setInterval(tick, 1500)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [caseId])

  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: 'smooth' })
  }, [lines, busy])

  async function say(text: string) {
    player.current?.pause()
    if (!voiceOn) return
    const language = /[؀-ۿ]/.test(text) ? 'ar' : 'en'
    const spoken = await speak(text, language).catch(() => null)
    if (!spoken) return
    setVoice(spoken.provider === 'elevenlabs' ? 'ElevenLabs' : spoken.provider || 'TTS')
    const audio = new Audio(URL.createObjectURL(spoken.audio))
    player.current = audio
    await audio.play().catch(() => undefined)
  }

  async function send(text: string, alternatives: string[] = [], meta?: string) {
    if (!text.trim()) return
    setLines((all) => [...all, { who: 'customer', text, meta }])
    setBusy('بيفكّر...')
    const started = performance.now()
    try {
      const reply = await converse(text, state, alternatives)
      setState(reply.state)
      if (reply.case) onCase(reply.case.case_id)
      const fields = reply.intake?.fields
      if (fields && reply.state.stage !== 'done' && !reply.case) {
        const known = [fields.order_number, fields.issue_type, fields.quantity ? `qty ${fields.quantity}` : null]
          .filter(Boolean)
          .join(' · ')
        setLines((all) => [
          ...all,
          {
            who: 'activity',
            text: `🧠 Intake agent: ${known || 'still missing details'}${reply.intake?.ready ? ' → ready to confirm' : ''}`,
          },
        ])
      }
      const seconds = ((performance.now() - started) / 1000).toFixed(1)
      const stage = STAGES[reply.state.stage] ?? reply.state.stage
      const caseState = reply.case ? ` · ${reply.case.state}` : ''
      setLines((all) => [
        ...all,
        { who: 'agent', text: reply.say, meta: `${stage}${caseState} · ${seconds}s` },
      ])
      setBusy(null)
      void say(reply.say)
    } catch (error) {
      setLines((all) => [
        ...all,
        {
          who: 'error',
          text: 'معلش، حصلت مشكلة وإحنا بنكمّل. جرّب تاني، أو قول «موظف».',
          meta: String((error as Error).message),
        },
      ])
      setBusy(null)
    }
  }

  async function toggleMic() {
    if (recording.current) {
      const wav = await recording.current.stop()
      recording.current = null
      setBusy('بيسمع...')
      try {
        const heard = await hear(wav)
        const meta = `🎤 ${heard.language}${heard.alternatives.length ? ` · ${heard.alternatives.join(' | ')}` : ''}`
        await send(heard.text, heard.alternatives, meta)
      } catch (error) {
        setLines((all) => [...all, { who: 'error', text: String((error as Error).message) }])
        setBusy(null)
      }
      return
    }
    player.current?.pause()
    try {
      recording.current = await record()
      setBusy('🔴 بيسجّل... اضغط تاني لما تخلص')
    } catch {
      setLines((all) => [...all, { who: 'error', text: 'المايك مش متاح في المتصفح ده.' }])
    }
  }

  function restart() {
    player.current?.pause()
    shown.current = new Set()
    setState(null)
    setLines([{ who: 'agent', text: GREETING }])
    void say('أهلاً بيك! قولّي إيه المشكلة في الأوردر بتاعك.')
  }

  const listening = recording.current !== null
  return (
    <section className="panel conversation" aria-label="Customer conversation">
      <header className="panel__head">
        <div>
          <p className="eyebrow">Customer</p>
          <h2>المحادثة</h2>
        </div>
        <label className="toggle">
          <input type="checkbox" checked={voiceOn} onChange={(e) => setVoiceOn(e.target.checked)} />
          صوت {voice && <span className="chip">{voice}</span>}
        </label>
      </header>
      <details className="orders" open>
        <summary>أوردراتي</summary>
        <Shop onProfile={() => restart()} />
      </details>
      <div className="chat" dir="auto">
        {lines.map((line, index) => (
          <div key={index} className={`bubble bubble--${line.who}`} dir="auto">
            <p>{line.text}</p>
            {line.meta && <small>{line.meta}</small>}
          </div>
        ))}
        {busy && <div className="typing">{busy}</div>}
        <div ref={bottom} />
      </div>
      <form
        className="composer"
        onSubmit={(event) => {
          event.preventDefault()
          const text = draft
          setDraft('')
          void send(text)
        }}
      >
        <button
          type="button"
          className={listening ? 'mic mic--on' : 'mic'}
          onClick={() => void toggleMic()}
          disabled={busy !== null && !listening}
        >
          {listening ? '⏹ خلصت' : '🎤 اتكلم'}
        </button>
        <input
          dir="auto"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="أو اكتب هنا..."
          disabled={busy !== null}
          aria-label="Message"
        />
        <button type="submit" disabled={busy !== null || !draft.trim()}>
          إرسال
        </button>
        <button type="button" className="ghost" onClick={restart}>
          جديدة
        </button>
      </form>
    </section>
  )
}
