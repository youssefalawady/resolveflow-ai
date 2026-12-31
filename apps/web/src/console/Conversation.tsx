import { Mic, Phone, PhoneOff, SendHorizontal, Square } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import {
  callTurn,
  converse,
  deskStatus,
  dialogKey,
  savedDialog,
  hear,
  recognitionHandoff,
  sayToStaff,
  speak,
  speakLive,
  startCall,
  type DialogReply,
  type DialogState,
  type Heard,
  type Voice,
} from './api'
import { openListener, playLive, ring, type Listener } from './call'
import { CallMe } from './CallMe'
import { icon } from './icon'
import { language, t, typed, type Text } from './language'
import { record, type Recording } from './recorder'

type Line = { who: 'customer' | 'agent' | 'staff' | 'error' | 'activity'; text: string }

const greeting = () =>
  t('Hi, tell me what went wrong with your order.', 'أهلاً بيك، قولّي إيه المشكلة في الأوردر بتاعك.')
/** The opening line has no text of its own, so it follows the page's language. */
const OPENING: Line = { who: 'agent', text: '' }

/** Longest a spoken reply may hold the call when its audio never reports an end. */
const MAX_REPLY_MS = 45_000

/** A step of playing a reply that has not finished in time, so the call can go on. */
function within<T>(ms: number, step: string, work: Promise<T>): Promise<T> {
  return Promise.race([
    work,
    new Promise<T>((_, reject) => setTimeout(() => reject(new Error(`${step} took over ${ms / 1000}s`)), ms)),
  ])
}

type CallState = 'off' | 'ringing' | 'speaking' | 'listening' | 'thinking'

const CALL_STATUS: Record<CallState, Text> = {
  off: ['', ''],
  ringing: ['Ringing…', 'بيرن…'],
  speaking: ['Mostafa is speaking', 'مصطفى بيتكلم'],
  listening: ['Listening, take your time', 'بسمعك، اتكلم براحتك'],
  thinking: ['Thinking…', 'بيفكّر…'],
}

function clock(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1000))
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

const DESK_POLL_MS = 1500
const NO_SPEECH_MS = 8000

/**
 * The customer's chat and call with the assistant. When the assistant hands the complaint to a
 * person, the same chat or call goes on with that person. Nothing internal is shown here: the
 * agents, the policy and the reasons are on the staff page.
 */
export function Conversation() {
  const [lines, setLines] = useState<Line[]>([OPENING])
  const [draft, setDraft] = useState('')
  const [key] = useState(dialogKey)
  const [saved] = useState(() => sessionStorage.getItem(key))
  const [busy, setBusy] = useState<string | null>(saved ? '…' : null)
  const pending = useRef<{ id: string; text: string } | null>(null)
  const [voiceOn, setVoiceOn] = useState(true)
  const recording = useRef<Recording | null>(null)
  const player = useRef<HTMLAudioElement | null>(null)
  // On a call, replies play through the listener's Web Audio context (see Listener.context).
  const stopSound = useRef<(() => void) | null>(null)
  const replyAudio = useRef<AbortController | null>(null)
  const soundTrouble = useRef(false)
  const bottom = useRef<HTMLDivElement | null>(null)
  // The complaint a person has, and which of their messages are already in the chat.
  const desk = useRef<{ caseId: string; caller: string | null } | null>(null)
  const [deskCase, setDeskCase] = useState<string | null>(null)
  const shown = useRef<Set<number>>(new Set())
  // On a call everything is spoken one after another, whoever it comes from.
  const speech = useRef<Promise<void>>(Promise.resolve())
  const stateNow = useRef<DialogState | null>(null)
  const listener = useRef<Listener<Heard> | null>(null)
  const inCall = useRef(false)
  // Each call gets a number; a loop left over from an earlier call stops as soon as it wakes.
  const callId = useRef(0)
  const [call, setCall] = useState<CallState>('off')
  const [callStarted, setCallStarted] = useState(0)
  const [now, setNow] = useState(0)
  const [level, setLevel] = useState(0)

  function follow(next: { caseId: string; caller: string | null } | null) {
    shown.current = new Set()
    desk.current = next
    setDeskCase(next?.caseId ?? null)
  }

  useEffect(() => {
    if (!saved) return
    let active = true
    const generation = callId.current
    void savedDialog('resume', saved).then((reply) => {
      if (!active || generation !== callId.current) return
      if (!reply) {
        sessionStorage.removeItem(key)
        return
      }
      stateNow.current = reply.state
      const restored = (reply.transcript ?? reply.state.history).map((line): Line => line.startsWith('customer: ')
        ? { who: 'customer', text: line.slice(10) }
        : { who: 'agent', text: line.slice(7) })
      if (reply.trimmed) restored.unshift({ who: 'activity', text: t('Some earlier messages were omitted.', 'بعض الرسائل السابقة غير معروضة.') })
      setLines(restored)
      if (reply.case?.state === 'ESCALATED') follow({ caseId: reply.case.case_id, caller: null })
    }).catch(() => {
      if (active) setLines([{ who: 'error', text: t('Could not restore chat.', 'تعذر استعادة المحادثة.') }])
    }).finally(() => { if (active) setBusy(null) })
    return () => { active = false }
  }, [key, saved])

  // While on a call: the call timer and the microphone meter.
  useEffect(() => {
    if (call === 'off') return
    const timer = setInterval(() => {
      setNow(Date.now())
      setLevel(listener.current?.level() ?? 0)
    }, 120)
    return () => clearInterval(timer)
  }, [call])

  // A person has the complaint: show, and on a call speak, what they say until they close it.
  useEffect(() => {
    if (!deskCase) return
    let alive = true
    let asking = false
    const tick = async () => {
      const target = desk.current
      if (asking || !target) return
      asking = true
      try {
        const status = await deskStatus(target.caseId, target.caller)
        for (const message of status.messages) {
          if (!alive) return
          if (shown.current.has(message.sequence)) continue
          shown.current.add(message.sequence)
          if (message.sender === 'customer') continue // already in the chat
          setLines((all) => [...all, { who: 'staff', text: message.text }])
          if (!inCall.current) say(message.text)
          else {
            await speakOnCall(message.text)
            if (alive && inCall.current && !status.closed) {
              setCall('listening')
              listener.current?.resume()
            }
          }
        }
        if (alive && status.closed) {
          setLines((all) => [...all, { who: 'activity', text: t('The complaint is closed', 'الشكوى اتقفلت') }])
          follow(null)
          if (inCall.current) hangUp()
        }
      } catch {
        // the next poll tries again
      } finally {
        asking = false
      }
    }
    void tick()
    const timer = setInterval(() => void tick(), DESK_POLL_MS)
    return () => {
      alive = false
      clearInterval(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deskCase])

  // Signing out, or in as somebody else, ends the call and the recording of the one before.
  useEffect(
    () => () => {
      callId.current += 1
      inCall.current = false
      listener.current?.close()
      listener.current = null
      void recording.current?.stop()
      player.current?.pause()
      stopSound.current?.()
      replyAudio.current?.abort()
    },
    [],
  )

  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: 'smooth' })
  }, [lines, busy])

  function silence() {
    replyAudio.current?.abort()
    player.current?.pause()
    stopSound.current?.()
  }

  /** Say once per page that a reply could not be played, and why. */
  function troubleWithSound(reason: string) {
    if (soundTrouble.current) return
    soundTrouble.current = true
    console.warn(`Reply not played: ${reason}`)
    setLines((all) => [...all, { who: 'error', text: t('Sound does not work in this browser, but you can read the reply here.', 'الصوت مش شغّال في المتصفح ده، بس تقدر تقرا الرد هنا.') }])
  }

  async function playThrough(context: AudioContext, sound: Blob, signal?: AbortSignal) {
    if (context.state !== 'running') await within(3000, 'Starting the speaker', context.resume())
    if (context.state !== 'running') throw new Error(`the speaker is ${context.state}`)
    const buffer = await within(5000, 'Decoding the reply', context.decodeAudioData(await sound.arrayBuffer()))
    if (signal?.aborted) return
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
        stop()
      }, buffer.duration * 1000 + 3000)
      source.onended = done
      stopSound.current = stop
      source.start()
    })
  }

  /** Play a reply while it is still being made; false when it has to be fetched whole instead. */
  async function playWhileMade(
    context: AudioContext,
    text: string,
    language: 'ar' | 'en',
    signal?: AbortSignal,
  ): Promise<boolean> {
    try {
      const [sound] = await Promise.all([
        within(15_000, 'Starting the reply', speakLive(text, language, signal)),
        context.state === 'running' ? undefined : within(3000, 'Starting the speaker', context.resume()),
      ])
      if (!sound) return false
      if (signal?.aborted || !inCall.current) {
        void sound.body.cancel().catch(() => undefined)
        return true
      }
      const live = playLive(context, sound.body, sound.rate)
      stopSound.current = live.stop
      const heard = await live.done
      if (stopSound.current === live.stop) stopSound.current = null
      return heard
    } catch (error) {
      if (signal?.aborted) return true // the caller spoke over it: nothing more to play
      console.warn(`Live reply not played: ${(error as Error).message}`)
      return false
    }
  }

  /** Speak a reply; resolves when it has been heard (or could not be played). */
  async function play(text: string, signal?: AbortSignal) {
    if (!signal) silence()
    if (!voiceOn && !inCall.current) return
    const language = /[؀-ۿ]/.test(text) ? 'ar' : 'en'
    const context = inCall.current ? (listener.current?.context ?? null) : null
    if (context && (await playWhileMade(context, text, language, signal))) return
    if (signal?.aborted) return
    const spoken = await speak(text, language, signal).catch((error: Error) => {
      if (!signal?.aborted) troubleWithSound(`TTS: ${error.message}`)
      return null
    })
    if (signal?.aborted) return
    if (!spoken) {
      troubleWithSound('TTS returned no audio')
      return
    }
    if (context) {
      try {
        await playThrough(context, spoken.audio, signal)
        return
      } catch (error) {
        troubleWithSound(`Web Audio: ${(error as Error).message}`)
      }
    }
    if (signal?.aborted) return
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
    live: () => boolean = () => true,
    voice: Voice = null,
  ): Promise<DialogReply | null> {
    if (!text.trim()) return null
    setLines((all) => [...all, { who: 'customer', text }])
    const person = desk.current
    if (person) {
      setBusy(null)
      await sayToStaff(person.caseId, text, person.caller).catch((error: Error) => {
        console.warn(`Message to staff failed: ${error.message}`)
        setLines((all) => [...all, { who: 'error', text: t('Your message was not delivered. Try again.', 'رسالتك ما وصلتش. جرّب تاني.') }])
      })
      return null
    }
    setBusy(t('Thinking…', 'بيفكّر…'))
    const current = stateNow.current
    const generation = callId.current
    if (!current && pending.current?.text !== text) pending.current = { id: crypto.randomUUID(), text }
    // A call (and what follows it) runs as the caller it identified, not the page's profile.
    const onCall = current !== null && (current.stage === 'identify' || current.stage === 'verify' || Boolean(current.caller))
    try {
      const reply =
        onCall && current
          ? await callTurn(text, current, alternatives, voice)
          : await converse(text, current, pending.current?.id ?? crypto.randomUUID(), alternatives, voice)
      if (!live()) return null // the call this belonged to has ended
      if (generation !== callId.current) return null
      stateNow.current = reply.state
      pending.current = null
      if (!onCall && reply.state.conversation_id) sessionStorage.setItem(key, reply.state.conversation_id)
      setLines((all) => [...all, { who: 'agent', text: reply.say }])
      setBusy(null)
      if (!inCall.current) {
        say(reply.say)
        handOver(reply)
      }
      return reply
    } catch (error) {
      if (!live()) return null
      console.warn(`Turn failed: ${(error as Error).message}`)
      setLines((all) => [
        ...all,
        { who: 'error', text: t('Sorry, something went wrong. Try again, or say “staff”.', 'معلش، حصلت مشكلة وإحنا بنكمّل. جرّب تاني، أو قول «موظف».') },
      ])
      setBusy(null)
      return null
    }
  }

  /** Go on with a person when the assistant passed the complaint to one. */
  function handOver(reply: DialogReply): boolean {
    if (reply.case?.state !== 'ESCALATED') return false
    follow({ caseId: reply.case.case_id, caller: reply.state.caller ?? null })
    return true
  }

  function speakOnCall(text: string): Promise<void> {
    const id = callId.current
    speech.current = speech.current.then(async () => {
      if (!inCall.current || callId.current !== id) return
      setCall('speaking')
      silence()
      const audio = new AbortController()
      replyAudio.current = audio
      listener.current?.resume(() => {
        silence()
        if (inCall.current && callId.current === id) setCall('listening')
      })
      try {
        await play(text, audio.signal)
      } finally {
        if (replyAudio.current === audio) replyAudio.current = null
      }
    })
    return speech.current
  }

  function hangUp() {
    const open = listener.current
    callId.current += 1
    inCall.current = false
    listener.current = null
    speech.current = Promise.resolve()
    silence()
    setCall('off')
    setBusy(null)
    if (!open) return
    open.close()
    setLines((all) => [...all, { who: 'activity', text: t('Call ended', 'المكالمة خلصت') }])
  }

  /** Ring the assistant: it answers, checks who is calling, then handles the complaint. */
  async function startTheCall() {
    if (inCall.current || listener.current || recording.current) return
    const id = ++callId.current
    silence()
    let opened: Listener<Heard>
    try {
      opened = await openListener(hear)
    } catch {
      if (callId.current !== id) return
      setLines((all) => [...all, { who: 'error', text: t('The microphone is not available in this browser.', 'المايك مش متاح في المتصفح ده.') }])
      return
    }
    if (callId.current !== id) {
      opened.close()
      return
    }
    opened.pause()
    listener.current = opened
    const live = () => inCall.current && callId.current === id
    inCall.current = true
    follow(null)
    pending.current = null
    sessionStorage.removeItem(key)
    stateNow.current = null
    setLines([{ who: 'activity', text: t('Calling Mostafa, the AI assistant', 'بتتصل بمصطفى، المساعد الذكي') }])
    setCallStarted(Date.now())
    setCall('ringing')
    await ring()
    try {
      if (!live()) return
      const hello = await startCall()
      if (!live()) return
      stateNow.current = hello.state
      const ticket = hello.handoff_ticket
      let failures = 0
      setLines((all) => [...all, { who: 'agent', text: hello.say }])
      await speakOnCall(hello.say)
      if (!live()) return
      while (live()) {
        await speech.current
        if (!live()) break
        setCall('listening')
        opened.resume()
        const said = await opened.next(desk.current ? undefined : NO_SPEECH_MS)
        if (said === null || !live()) break
        opened.pause()
        setCall('thinking')
        setBusy(t('Listening…', 'بيسمع…'))
        const heard = said ? await said.heard.catch(() => null) : null
        if (!live()) break
        if (!heard || !heard.text.trim()) {
          setBusy(null)
          if (desk.current) continue
          failures += 1
          const first = failures === 1
          let message = first
            ? t('I didn’t catch that. Please repeat.', 'ما سمعتش كويس. ممكن تعيد؟')
            : t('I couldn’t connect you to staff. Please try again.', 'ما قدرتش أوصلك بموظف. جرّب تاني.')
          if (!first && ticket) {
            const receipt = await recognitionHandoff(
              ticket, stateNow.current?.language ?? language(), stateNow.current,
            ).catch(() => null)
            if (!live()) break
            if (receipt) {
              follow({ caseId: receipt.case_id, caller: receipt.caller })
              message = t('I’ve asked a staff member to help. Please stay on the line.', 'طلبت موظف يساعدك. خليك معايا على الخط.')
            }
          }
          setLines((all) => [...all, { who: 'agent', text: message }])
          await speakOnCall(message)
          if (!first && !desk.current) break
          continue
        }
        failures = 0
        const reply = await send(heard.text, heard.alternatives, live, heard.voice)
        if (!reply || !live()) continue
        const handedOff = handOver(reply)
        await speakOnCall(reply.say)
        if (!live()) break
        // Handed to a person: the line stays open and the caller talks with them.
        if (!handedOff && reply.state.stage === 'done') break
      }
      if (!live()) return
    } catch (error) {
      if (!live()) return
      console.warn(`Call failed: ${(error as Error).message}`)
      setLines((all) => [...all, { who: 'error', text: t('The call dropped. Try calling again.', 'المكالمة اتقطعت. جرّب تتصل تاني.') }])
    }
    hangUp()
  }

  async function toggleMic() {
    if (recording.current) {
      const wav = await recording.current.stop()
      recording.current = null
      setBusy(t('Listening…', 'بيسمع…'))
      try {
        const heard = await hear(wav)
        await send(heard.text, heard.alternatives, undefined, heard.voice)
      } catch (error) {
        console.warn(`Recording not understood: ${(error as Error).message}`)
        setLines((all) => [...all, { who: 'error', text: t('I did not hear that well. Try again.', 'ما سمعتش كويس. جرّب تاني.') }])
        setBusy(null)
      }
      return
    }
    silence()
    try {
      recording.current = await record()
      setBusy(t('Recording, press again when you finish', 'بيسجّل، اضغط تاني لما تخلص'))
    } catch {
      setLines((all) => [...all, { who: 'error', text: t('The microphone is not available in this browser.', 'المايك مش متاح في المتصفح ده.') }])
    }
  }

  async function restart() {
    if (busy !== null) return
    const state = stateNow.current
    if (state?.conversation_id) {
      const call = state.stage === 'identify' || state.stage === 'verify' || Boolean(state.caller) || !sessionStorage.getItem(key)
      setBusy('…')
      try {
        await savedDialog('forget', state.conversation_id, call)
      } catch {
        setLines((lines) => [...lines, { who: 'error', text: t('Could not delete chat. Retry reset.', 'تعذر حذف المحادثة. حاول مرة أخرى.') }])
        return
      } finally {
        setBusy(null)
      }
    }
    hangUp()
    follow(null)
    pending.current = null
    sessionStorage.removeItem(key)
    stateNow.current = null
    setLines([OPENING])
    say(greeting())
  }

  const listening = recording.current !== null
  return (
    <section className="conversation" aria-label="Assistant">
      {call === 'off' ? (
        <>
          <button type="button" className="primary call-button" onClick={() => void startTheCall()}>
            <Phone {...icon} />
            {t('Call Mostafa', 'اتصل بمصطفى')}
          </button>
          <CallMe />
        </>
      ) : (
        <div className={`callbar callbar--${call}`}>
          <strong role="status">{t(...CALL_STATUS[call])}</strong>
          <span className="callbar__time">{clock(now - callStarted)}</span>
          <span className="callbar__meter" aria-hidden="true">
            <span style={{ transform: `scaleX(${call === 'listening' ? level : 0})` }} />
          </span>
          <button type="button" onClick={hangUp}>
            <PhoneOff {...icon} />
            {t('End the call', 'إنهاء المكالمة')}
          </button>
        </div>
      )}
      <div className="chat">
        {lines.map((line, index) => (
          <div key={index} className={`bubble bubble--${line.who}`} dir="auto">
            <p>{line.text || greeting()}</p>
            {line.who === 'staff' && <small>{t('Customer service', 'موظف خدمة العملاء')}</small>}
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
        <input
          dir={typed(draft)}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder={t('Or write here', 'أو اكتب هنا')}
          disabled={call !== 'off' || busy !== null}
          aria-label="Message"
        />
        <button
          type="button"
          className={listening ? 'danger mic--on' : 'quiet'}
          aria-label={listening ? t('Done speaking', 'خلصت كلام') : t('Record a message', 'سجّل رسالة')}
          title={listening ? t('Done speaking', 'خلصت كلام') : t('Record a message', 'سجّل رسالة')}
          onClick={() => void toggleMic()}
          disabled={call !== 'off' || (busy !== null && !listening)}
        >
          {listening ? <Square {...icon} /> : <Mic {...icon} />}
        </button>
        <button
          type="submit"
          className="primary"
          aria-label={t('Send', 'إرسال')}
          title={t('Send', 'إرسال')}
          disabled={call !== 'off' || busy !== null || !draft.trim()}
        >
          <SendHorizontal {...icon} className="icon-directional" />
        </button>
      </form>
      <footer className="conversation__foot">
        <label className="toggle">
          <input type="checkbox" checked={voiceOn} onChange={(e) => setVoiceOn(e.target.checked)} />
          {t('Read replies aloud', 'اسمع الردود بالصوت')}
        </label>
        <button type="button" className="link" onClick={restart}>
          {t('New chat', 'محادثة جديدة')}
        </button>
      </footer>
    </section>
  )
}
