// A hands-free call: the microphone stays open, and each time the caller stops talking the
// last utterance comes out as a WAV file. Echo cancellation helps isolate caller speech.

import { toWav } from './recorder'

export type Listener = {
  /** Undefined indicates a no-speech deadline; null indicates a closed call. */
  next: (idleMs?: number) => Promise<Blob | null | undefined>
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
const MIN_SPEECH_S = 0.2
const MAX_SPEECH_S = 25
const PRE_ROLL_FRAMES = 6

export async function openListener(): Promise<Listener> {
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
  const ready: Blob[] = []
  let waiting: ((wav: Blob | null | undefined) => void) | null = null
  let onSpeechStart: (() => void) | undefined
  let idleTimer: ReturnType<typeof setTimeout> | undefined

  const deliver = (wav: Blob | null | undefined) => {
    clearTimeout(idleTimer)
    if (waiting) {
      const resolve = waiting
      waiting = null
      resolve(wav)
    } else if (wav) ready.push(wav)
  }

  const finish = () => {
    const length = utterance.reduce((total, chunk) => total + chunk.length, 0)
    const spoken = length / context.sampleRate - quietSeconds
    if (spoken >= MIN_SPEECH_S) {
      const pcm = new Float32Array(length)
      let offset = 0
      for (const chunk of utterance) {
        pcm.set(chunk, offset)
        offset += chunk.length
      }
      deliver(toWav(pcm, context.sampleRate))
    }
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
    quietSeconds = rms > threshold * 0.7 ? 0 : quietSeconds + frameSeconds
    const total = utterance.length * frameSeconds
    if (quietSeconds >= SILENCE_TO_END_S || total >= MAX_SPEECH_S) finish()
  }
  source.connect(processor)
  processor.connect(context.destination)

  return {
    next(idleMs) {
      const wav = ready.shift()
      if (wav) return Promise.resolve(wav)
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
