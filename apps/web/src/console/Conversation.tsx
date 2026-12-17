import { useEffect, useRef, useState } from 'react'

import { converse, hear, speak, type DialogState } from './api'
import { record, type Recording } from './recorder'

type Line = { who: 'customer' | 'agent' | 'error'; text: string; meta?: string }

const GREETING = 'أهلاً بيك! قولّي إيه المشكلة في الأوردر بتاعك.\nHi! Tell me what went wrong with your order.'

const STAGES: Record<string, string> = {
  intake: 'فهم الشكوى',
  confirm: 'تأكيد',
  choose: 'اختيار الحل',
  confirm_choice: 'تأكيد الحل',
  done: 'خلصت',
}

const ORDERS = [
  ['ORD-4572', 'Electric kettle ×1', 'delivered 3 days ago, carrier reported damage'],
  ['ORD-1188', 'Bluetooth speaker ×1, Desk lamp ×2', 'delivered 2 days ago, 1 lamp short'],
  ['ORD-3310', 'Desk lamp ×1', 'shipped, 4 days late, arriving tomorrow'],
]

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
      setLines((all) => [...all, { who: 'error', text: String((error as Error).message) }])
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
      <details className="orders">
        <summary>أوردرات العميل التجريبي</summary>
        <table>
          <tbody>
            {ORDERS.map(([order, items, status]) => (
              <tr key={order}>
                <td>{order}</td>
                <td>{items}</td>
                <td>{status}</td>
              </tr>
            ))}
          </tbody>
        </table>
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
