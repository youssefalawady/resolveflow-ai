// A hands-free call: the microphone stays open, and each time the caller stops talking the
// last utterance comes out as a WAV file. Echo cancellation helps isolate caller speech.

import { toWav } from './recorder'

export type Listener<T> = {
  /**
   * The next thing the caller says, being recognised already. Undefined when nobody spoke for
   * idleMs, null once the call is closed.
   */
  next: (idleMs?: number) => Promise<{ heard: Promise<T> } | null | undefined>
  pause: () => void
  resume: (onSpeechStart?: () => void) => void
  close: () => void
  /** 0-1 loudness of the microphone right now, for a meter. */
  level: () => number
  /**
   * The call's audio clock. Replies play through it: it starts after the microphone opens, so it
   * follows the output a headset switches to for a call, where an earlier one can stall.
   */
  context: AudioContext
}

const SILENCE_TO_END_S = 0.9
/**
 * After this much silence the words so far are sent for recognition, without waiting to be sure the
 * caller finished. If they go on, that result is dropped and the whole utterance is sent later.
 */
const SILENCE_TO_RECOGNISE_S = 0.4
const MIN_SPEECH_S = 0.2
const MAX_SPEECH_S = 25
const PRE_ROLL_FRAMES = 6

export async function openListener<T>(recognise: (wav: Blob) => Promise<T>): Promise<Listener<T>> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  })
  const context = new AudioContext()
  const source = context.createMediaStreamSource(stream)
  const processor = context.createScriptProcessor(2048, 1, 1)
  const frameSeconds = 2048 / context.sampleRate

  let paused = false
  let closed = false
  let floor = 0.01
  let loudFrames = 0
  let quietSeconds = 0
  let speaking = false
  let current = 0
  let utterance: Float32Array[] = []
  let recent: Float32Array[] = []
  type Utterance = { heard: Promise<T> }
  let early: Utterance | null = null // recognition started in the pause the caller is in now
  const ready: Utterance[] = []
  let waiting: ((said: Utterance | null | undefined) => void) | null = null
  let onSpeechStart: (() => void) | undefined
  let idleTimer: ReturnType<typeof setTimeout> | undefined

  const deliver = (said: Utterance | null | undefined) => {
    clearTimeout(idleTimer)
    if (waiting) {
      const resolve = waiting
      waiting = null
      resolve(said)
    } else if (said) ready.push(said)
  }

  /** Send the utterance so far for recognition; null when it is too short to be speech. */
  const send = (): Utterance | null => {
    const length = utterance.reduce((total, chunk) => total + chunk.length, 0)
    if (length / context.sampleRate - quietSeconds < MIN_SPEECH_S) return null
    const pcm = new Float32Array(length)
    let offset = 0
    for (const chunk of utterance) {
      pcm.set(chunk, offset)
      offset += chunk.length
    }
    const heard = recognise(toWav(pcm, context.sampleRate))
    heard.catch(() => undefined) // it may be dropped; whoever takes it sees the error
    return { heard }
  }

  const finish = () => {
    const said = early ?? send()
    if (said) deliver(said)
    early = null
    speaking = false
    utterance = []
    quietSeconds = 0
    loudFrames = 0
  }

  processor.onaudioprocess = (event) => {
    const frame = new Float32Array(event.inputBuffer.getChannelData(0))
    let sum = 0
    for (const sample of frame) sum += sample * sample
    const rms = Math.sqrt(sum / frame.length)
    current = rms
    if (paused || closed) return
    const threshold = Math.max(0.015, floor * 3)
    if (!speaking) {
      floor = floor * 0.95 + Math.min(rms, 0.05) * 0.05
      recent = [...recent.slice(-(PRE_ROLL_FRAMES - 1)), frame]
      loudFrames = rms > threshold ? loudFrames + 1 : 0
      if (loudFrames >= 3) {
        speaking = true
        utterance = [...recent]
        quietSeconds = 0
        onSpeechStart?.()
      }
      return
    }
    utterance.push(frame)
    if (rms > threshold * 0.7) {
      quietSeconds = 0
      early = null // still talking
    } else quietSeconds += frameSeconds
    if (!early && quietSeconds >= SILENCE_TO_RECOGNISE_S && quietSeconds < SILENCE_TO_END_S) early = send()
    const total = utterance.length * frameSeconds
    if (quietSeconds >= SILENCE_TO_END_S || total >= MAX_SPEECH_S) finish()
  }
  source.connect(processor)
  processor.connect(context.destination)

  return {
    next(idleMs) {
      const said = ready.shift()
      if (said) return Promise.resolve(said)
      if (closed) return Promise.resolve(null)
      return new Promise((resolve) => {
        waiting = resolve
        if (idleMs !== undefined) {
          const expire = () => {
            if (speaking) idleTimer = setTimeout(expire, 250)
            else deliver(undefined)
          }
          idleTimer = setTimeout(expire, idleMs)
        }
      })
    },
    pause() {
      paused = true
      onSpeechStart = undefined
      speaking = false
      early = null
      utterance = []
      ready.length = 0
    },
    resume(callback) {
      onSpeechStart = callback
      if (paused) {
        paused = false
        recent = []
        loudFrames = 0
      }
    },
    close() {
      if (closed) return
      closed = true
      processor.disconnect()
      source.disconnect()
      stream.getTracks().forEach((track) => track.stop())
      void context.close()
      deliver(null)
    },
    level: () => Math.min(1, current * 12),
    context,
  }
}

export type LiveSound = {
  /** Resolves true when all of it has been heard (or stopped), false when no sound came. */
  done: Promise<boolean>
  stop: () => void
}

const LEAD_S = 0.15 // sound collected before starting, so a late piece leaves no gap
const STALL_MS = 8000

/** Play 16-bit mono PCM while it is still arriving. */
export function playLive(context: AudioContext, body: ReadableStream<Uint8Array>, rate: number): LiveSound {
  const reader = body.getReader()
  const playing = new Set<AudioBufferSourceNode>()
  let stopped = false
  let wake: () => void = () => undefined
  const stoppedEarly = new Promise<void>((resolve) => (wake = resolve))

  const run = async (): Promise<boolean> => {
    let rest = new Uint8Array(0)
    let next = 0 // when the last scheduled piece ends, on the context's clock
    const schedule = () => {
      const samples = rest.length >> 1
      if (!samples) return
      const buffer = context.createBuffer(1, samples, rate)
      const channel = buffer.getChannelData(0)
      const view = new DataView(rest.buffer, rest.byteOffset, samples * 2)
      for (let i = 0; i < samples; i += 1) channel[i] = view.getInt16(i * 2, true) / 32768
      rest = rest.slice(samples * 2)
      const source = context.createBufferSource()
      source.buffer = buffer
      source.connect(context.destination)
      source.onended = () => playing.delete(source)
      playing.add(source)
      const at = Math.max(next, context.currentTime + 0.02)
      source.start(at)
      next = at + buffer.duration
    }
    try {
      while (!stopped) {
        let timer: ReturnType<typeof setTimeout> | undefined
        const stalled = new Promise<never>((_, reject) => {
          timer = setTimeout(() => reject(new Error('the sound stopped arriving')), STALL_MS)
        })
        const { done, value } = await Promise.race([reader.read(), stalled]).finally(() => clearTimeout(timer))
        if (stopped || done) break
        const joined = new Uint8Array(rest.length + value.length)
        joined.set(rest)
        joined.set(value, rest.length)
        rest = joined
        if (rest.length >= LEAD_S * rate * 2) schedule()
      }
    } catch (error) {
      console.warn(`Live reply cut short: ${(error as Error).message}`)
      void reader.cancel().catch(() => undefined)
    }
    if (!stopped) schedule()
    if (!next) return stopped
    const left = Math.max(0, next - context.currentTime) * 1000
    await Promise.race([new Promise((resolve) => setTimeout(resolve, left + 50)), stoppedEarly])
    return true
  }

  return {
    done: run(),
    stop() {
      stopped = true
      void reader.cancel().catch(() => undefined)
      for (const source of playing) source.stop()
      playing.clear()
      wake()
    },
  }
}

/** An Egyptian ring-back tone (425 Hz), twice. */
export async function ring(): Promise<void> {
  const context = new AudioContext()
  const gain = context.createGain()
  gain.gain.value = 0
  gain.connect(context.destination)
  const tone = context.createOscillator()
  tone.frequency.value = 425
  tone.connect(gain)
  const start = context.currentTime + 0.05
  for (const at of [0, 1.4]) {
    gain.gain.setValueAtTime(0.12, start + at)
    gain.gain.setValueAtTime(0, start + at + 1)
  }
  tone.start(start)
  tone.stop(start + 2.5)
  await new Promise((resolve) => setTimeout(resolve, 2600))
  await context.close()
}
