import { useEffect, useRef, useState } from 'react'

import {
  callTurn,
  caseDetail,
  converse,
  hear,
  money,
  speak,
  startCall,
  type DialogReply,
  type DialogState,
  type TimelineEntry,
} from './api'
import { openListener, ring, type Listener } from './call'
import { Shop } from './Shop'
import { record, type Recording } from './recorder'

type Line = { who: 'customer' | 'agent' | 'error' | 'activity'; text: string; meta?: string }

const GREETING = 'أهلاً بيك! قولّي إيه المشكلة في الأوردر بتاعك.\nHi! Tell me what went wrong with your order.'

/** Longest a spoken reply may hold the call when its audio never reports an end. */
const MAX_REPLY_MS = 45_000

/** A step of playing a reply that has not finished in time, so the call can go on. */
function within<T>(ms: number, step: string, work: Promise<T>): Promise<T> {
  return Promise.race([
    work,
    new Promise<T>((_, reject) => setTimeout(() => reject(new Error(`${step} took over ${ms / 1000}s`)), ms)),
  ])
}

const STAGES: Record<string, string> = {
  identify: 'التعرّف عليك',
  intake: 'فهم الشكوى',
  confirm: 'تأكيد',
  choose: 'اختيار الحل',
  confirm_choice: 'تأكيد الحل',
  done: 'خلصت',
}

type CallState = 'off' | 'ringing' | 'speaking' | 'listening' | 'thinking'

const CALL_STATUS: Record<CallState, string> = {
  off: '',
  ringing: '📞 بيرن...',
  speaking: '🗣️ مصطفى بيتكلم',
  listening: '👂 بسمعك... اتكلم براحتك',
  thinking: '💭 بيفكّر...',
}

function clock(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1000))
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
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
  // On a call, replies play through Web Audio, unlocked by the click that rings: Chrome may
  // refuse to start an <audio> element that long after the click.
  const output = useRef<AudioContext | null>(null)
  const stopSound = useRef<(() => void) | null>(null)
  const soundTrouble = useRef(false)
  const bottom = useRef<HTMLDivElement | null>(null)
  const shown = useRef<Set<number>>(new Set())
  const stateNow = useRef<DialogState | null>(null)
  const listener = useRef<Listener | null>(null)
  const inCall = useRef(false)
  // Each call gets a number; a loop left over from an earlier call stops as soon as it wakes.
  const callId = useRef(0)
  const [call, setCall] = useState<CallState>('off')
  const [callStarted, setCallStarted] = useState(0)
  const [now, setNow] = useState(0)
  const [level, setLevel] = useState(0)
  const caseId = state?.case_id ?? null

  function remember(next: DialogState | null) {
    stateNow.current = next
    setState(next)
  }

  // While on a call: the call timer and the microphone meter.
  useEffect(() => {
    if (call === 'off') return
    const timer = setInterval(() => {
      setNow(Date.now())
      setLevel(listener.current?.level() ?? 0)
    }, 120)
    return () => clearInterval(timer)
  }, [call])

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

  function silence() {
    player.current?.pause()
    stopSound.current?.()
  }

  /** Say once per page that a reply could not be played, and why. */
  function troubleWithSound(reason: string) {
    if (soundTrouble.current) return
    soundTrouble.current = true
    setLines((all) => [...all, { who: 'error', text: 'صوت مصطفى ما اشتغلش في المتصفح ده.', meta: reason }])
  }

  async function playThrough(context: AudioContext, sound: Blob) {
    if (context.state !== 'running') await within(3000, 'Starting the speaker', context.resume())
    if (context.state !== 'running') throw new Error(`the speaker is ${context.state}`)
    const buffer = await within(5000, 'Decoding the reply', context.decodeAudioData(await sound.arrayBuffer()))
    const source = context.createBufferSource()
    source.buffer = buffer
    source.connect(context.destination)
    await new Promise<void>((resolve) => {
      const done = () => {
        clearTimeout(limit)
        if (stopSound.current === stop) stopSound.current = null
        resolve()
      }
      const stop = () => {
        try {
          source.stop()
        } catch {
          // it had not started yet
        }
        done()
      }
      const limit = setTimeout(() => {
        troubleWithSound(`The speaker did not finish a ${buffer.duration.toFixed(1)}s reply (${context.state})`)
        done()
      }, buffer.duration * 1000 + 3000)
      source.onended = done
      stopSound.current = stop
      source.start()
    })
  }

  /** Speak a reply; resolves when it has been heard (or could not be played). */
  async function play(text: string) {
    silence()
    if (!voiceOn && !inCall.current) return
    const language = /[؀-ۿ]/.test(text) ? 'ar' : 'en'
    const spoken = await speak(text, language).catch((error: Error) => {
      troubleWithSound(`TTS: ${error.message}`)
      return null
    })
    if (!spoken) {
      troubleWithSound('TTS returned no audio')
      return
    }
    setVoice(spoken.provider === 'elevenlabs' ? 'ElevenLabs' : spoken.provider || 'TTS')
    const context = inCall.current ? output.current : null
    if (context) {
      try {
        await playThrough(context, spoken.audio)
        return
      } catch (error) {
        troubleWithSound(`Web Audio: ${(error as Error).message}`)
      }
    }
    const audio = new Audio(URL.createObjectURL(spoken.audio))
    player.current = audio
    await new Promise<void>((resolve) => {
      // Never wait forever: a reply that does not start or end still lets the call go on.
      let limit = setTimeout(resolve, MAX_REPLY_MS)
      audio.onloadedmetadata = () => {
        if (!Number.isFinite(audio.duration)) return
        clearTimeout(limit)
        limit = setTimeout(resolve, audio.duration * 1000 + 3000)
      }
      const started = setTimeout(() => {
        troubleWithSound('The reply did not start playing within 5s: check the output device')
        audio.pause()
      }, 5000)
      audio.onplaying = () => clearTimeout(started)
      audio.onended = () => resolve()
      audio.onerror = () => resolve()
      audio.onpause = () => {
        clearTimeout(started)
        resolve()
      }
      audio.play().catch((error: Error) => {
        troubleWithSound(`${error.name}: ${error.message}`)
        resolve()
      })
    })
  }

  function say(text: string) {
    void play(text)
  }

  async function send(
    text: string,
    alternatives: string[] = [],
    meta?: string,
    live: () => boolean = () => true,
  ): Promise<DialogReply | null> {
    if (!text.trim()) return null
    setLines((all) => [...all, { who: 'customer', text, meta }])
    setBusy('بيفكّر...')
    const started = performance.now()
    const current = stateNow.current
    // A call (and what follows it) runs as the caller it identified, not the page's profile.
    const onCall = current !== null && (current.stage === 'identify' || Boolean(current.caller))
    try {
      const reply =
        onCall && current
          ? await callTurn(text, current, alternatives)
          : await converse(text, current, alternatives)
      if (!live()) return null // the call this belonged to has ended
      if (onCall && !current?.caller && reply.state.caller) {
        setLines((all) => [
          ...all,
          {
            who: 'activity',
            text: `🪪 Identity check: name + ${reply.state.caller_order} match the order's customer → caller verified`,
          },
        ])
      }
      remember(reply.state)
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
      if (!inCall.current) say(reply.say)
      return reply
    } catch (error) {
      if (!live()) return null
      setLines((all) => [
        ...all,
        {
          who: 'error',
          text: 'معلش، حصلت مشكلة وإحنا بنكمّل. جرّب تاني، أو قول «موظف».',
          meta: String((error as Error).message),
        },
      ])
      setBusy(null)
      return null
    }
  }

  async function speakOnCall(text: string) {
    setCall('speaking')
    listener.current?.pause()
    await play(text)
  }

  function hangUp() {
    const open = listener.current
    callId.current += 1
    inCall.current = false
    listener.current = null
    silence()
    setCall('off')
    setBusy(null)
    if (!open) return
    open.close()
    setLines((all) => [...all, { who: 'activity', text: '📴 المكالمة خلصت' }])
  }

  /** Ring the assistant: it answers, checks who is calling, then handles the complaint. */
  async function startTheCall() {
    if (inCall.current) return
    silence()
    // Still inside the click: the one moment the browser surely lets the page make sound.
    if (typeof AudioContext !== 'undefined') {
      output.current ??= new AudioContext()
      void output.current.resume().catch(() => undefined)
    }
    let opened: Listener
    try {
      opened = await openListener()
    } catch {
      setLines((all) => [...all, { who: 'error', text: 'المايك مش متاح في المتصفح ده.' }])
      return
    }
    opened.pause()
    listener.current = opened
    const id = (callId.current += 1)
    const live = () => inCall.current && callId.current === id
    inCall.current = true
    shown.current = new Set()
    remember(null)
    setLines([{ who: 'activity', text: '📞 بتتصل بمصطفى، المساعد الذكي...' }])
    setCallStarted(Date.now())
    setCall('ringing')
    await ring()
    try {
      if (!live()) return
      const hello = await startCall()
      if (!live()) return
      remember(hello.state)
      setLines((all) => [...all, { who: 'agent', text: hello.say, meta: `📞 ${STAGES.identify}` }])
      await speakOnCall(hello.say)
      if (!live()) return
      while (live()) {
        setCall('listening')
        opened.resume()
        const wav = await opened.next()
        if (!wav || !live()) break
        opened.pause()
        setCall('thinking')
        setBusy('بيسمع...')
        const heard = await hear(wav).catch(() => null)
        if (!live()) break
        if (!heard || !heard.text.trim()) {
          setBusy(null)
          continue
        }
        const meta = `🎤 ${heard.language}${heard.alternatives.length ? ` · ${heard.alternatives.join(' | ')}` : ''}`
        const reply = await send(heard.text, heard.alternatives, meta, live)
        if (!reply || !live()) continue
        await speakOnCall(reply.say)
        if (reply.state.stage === 'done') break
      }
      if (!live()) return
    } catch (error) {
      if (!live()) return
      setLines((all) => [...all, { who: 'error', text: String((error as Error).message) }])
    }
    hangUp()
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
    silence()
    try {
      recording.current = await record()
      setBusy('🔴 بيسجّل... اضغط تاني لما تخلص')
    } catch {
      setLines((all) => [...all, { who: 'error', text: 'المايك مش متاح في المتصفح ده.' }])
    }
  }

  function restart() {
    hangUp()
    shown.current = new Set()
    remember(null)
    setLines([{ who: 'agent', text: GREETING }])
    say('أهلاً بيك! قولّي إيه المشكلة في الأوردر بتاعك.')
  }

  const listening = recording.current !== null
  return (
    <section className="panel conversation" aria-label="Customer conversation">
      <header className="panel__head">
        <div>
          <p className="eyebrow">Customer</p>
          <h2>المحادثة</h2>
        </div>
        {call === 'off' ? (
          <button type="button" className="call-button" onClick={() => void startTheCall()}>
            📞 اتصل بمصطفى
          </button>
        ) : (
          <button type="button" className="call-button call-button--end" onClick={hangUp}>
            📴 إنهاء المكالمة
          </button>
        )}
        <label className="toggle">
          <input type="checkbox" checked={voiceOn} onChange={(e) => setVoiceOn(e.target.checked)} />
          صوت {voice && <span className="chip">{voice}</span>}
        </label>
      </header>
      <details className="orders" open>
        <summary>أوردراتي</summary>
        <Shop onProfile={() => restart()} />
      </details>
      {call !== 'off' && (
        <div className={`callbar callbar--${call}`} role="status">
          <span className="callbar__dot" />
          <strong>{CALL_STATUS[call]}</strong>
          <span className="callbar__meter">
            <span style={{ width: `${Math.round((call === 'listening' ? level : 0) * 100)}%` }} />
          </span>
          <span className="callbar__time">{clock(now - callStarted)}</span>
        </div>
      )}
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
