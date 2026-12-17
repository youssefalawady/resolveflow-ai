import type { Lang } from './engine'

export type Events = {
  level?: (value: number) => void
  onset: (at: number) => void
  end: (at: number) => void
  partial: (text: string) => void
  final: (id: string, text: string) => void
  fault: () => void
}
export interface Input {
  open(events: Events, signal: AbortSignal): Promise<void>
  close(): void
}
export interface Output {
  play(
    text: string,
    lang: Lang,
    signal: AbortSignal,
    audio: () => void,
    start: () => void,
  ): Promise<void>
}

async function token(provider: string, signal: AbortSignal) {
  const res = await fetch('/api/voice-lab/tokens/' + provider, { method: 'POST', signal })
  if (!res.ok) throw Error('Provider unavailable')
  return (await res.json()) as { token: string; region: string }
}

// AudioWorklet runs at 16 kHz. Require sustained energy and separate start and release thresholds.
export class Detector {
  active = false
  private run = 0
  private quiet = 0
  private floor = 0.0006
  private started = 0
  private lastVoice = 0
  edgeTime = 0
  level = 0
  private duration = 0
  push(frame: Float32Array, now = performance.now()) {
    const rms = Math.sqrt(frame.reduce((s, x) => s + x * x, 0) / frame.length)
    this.level = rms
    const ms = frame.length / 16
    if (!this.active) {
      if (rms > Math.max(0.005, this.floor * 2.6)) {
        if (!this.run) this.started = now - ms
        this.run += ms
      } else {
        this.run = Math.max(0, this.run - ms)
        this.floor = 0.99 * this.floor + 0.01 * rms
      }
      if (this.run >= 64) {
        this.edgeTime = this.started
        this.lastVoice = now
        this.active = true
        this.duration = this.run
        this.run = 0
        return 'start'
      }
    } else {
      this.duration += ms
      this.quiet = rms > Math.max(0.003, this.floor * 1.7) ? 0 : this.quiet + ms
      if (!this.quiet) this.lastVoice = now
      if (this.quiet >= 640 || this.duration >= 18000) {
        this.edgeTime = this.lastVoice
        this.active = false
        this.quiet = 0
        return 'end'
      }
    }
  }
}
export class Scribe implements Input {
  private stop = () => {}
  close() {
    this.stop()
  }
  async open(events: Events, signal: AbortSignal) {
    this.close()
    const ctx = new AudioContext({ sampleRate: 16000 })
    let mic: MediaStream | undefined, socket: WebSocket | undefined, node: AudioWorkletNode | undefined
    let closed = false
    const local = new AbortController()
    const stop = () => {
      if (closed) return
      closed = true
      local.abort()
      signal.removeEventListener('abort', stop)
      mic?.getTracks().forEach((track) => track.stop())
      if (node) {
        node.port.onmessage = null
        node.disconnect()
      }
      socket?.close()
      void ctx.close()
    }
    this.stop = stop
    signal.addEventListener('abort', stop, { once: true })
    try {
      await ctx.resume()
      mic = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      })
      if (closed) {
        mic.getTracks().forEach((track) => track.stop())
        throw Error('Cancelled')
      }
      const auth = await token('elevenlabs', local.signal)
      await ctx.audioWorklet.addModule('/pcm-capture-worklet.js')
      if (closed) throw Error('Cancelled')
      const params = new URLSearchParams({
        token: auth.token,
        model_id: 'scribe_v3_live',
        multilang_mode: 'true',
        commit_strategy: 'manual',
        audio_format: 'pcm_16000',
      })
      const ws = (socket = new WebSocket('wss://api.elevenlabs.io/v1/speech-to-text/realtime?' + params))
      let pending: string | undefined
      const vad = new Detector()
      let samples: number[] = []
      await new Promise<void>((resolve, reject) => {
        local.signal.addEventListener('abort', () => reject(Error('Closed')), { once: true })
        let ready = false
        function fail() {
          if (closed) return
          stop()
          if (ready) events.fault()
          else reject(Error('Connection failed'))
        }
        ws.onclose = ws.onerror = fail
        ws.onmessage = (e) => {
          if (closed) return
          try {
            const msg = JSON.parse(e.data)
            const kind = msg.message_type
            if (kind === 'session_started') {
              ready = true
              resolve()
            } else if (kind === 'partial_transcript') events.partial(msg.text ?? '')
            else if (kind === 'committed_transcript') {
              if (pending) {
                const id = pending
                pending = undefined
                events.final(id, msg.text ?? '')
              }
            } else if (kind !== 'committed_transcript_with_timestamps') fail()
          } catch {
            fail()
          }
        }
      })
      if (closed) return
      mic.getAudioTracks().forEach(
        (track) =>
          (track.onended = () => {
            if (!closed) events.fault()
          }),
      )
      node = new AudioWorkletNode(ctx, 'pcm-capture')
      node.onprocessorerror = () => {
        if (!closed) events.fault()
      }
      let lastMeter = 0,
        peak = 0,
        lastSend = performance.now()
      node.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
        if (closed || pending) return
        const now = performance.now()
        const edge = vad.push(data, now)
        peak = Math.max(peak, vad.level)
        if (now - lastMeter > 100) {
          events.level?.(peak)
          peak = 0
          lastMeter = now
        }
        for (const x of data) samples.push(Math.round(Math.max(-1, Math.min(1, x)) * 32767))
        if (edge === 'start') events.onset(vad.edgeTime)
        if (!vad.active && !edge && now - lastSend > 4000 && ws.readyState === 1) {
          // Keep the connection active without transmitting ambient room noise.
          ws.send(
            JSON.stringify({
              message_type: 'input_audio_chunk',
              sample_rate: 16000,
              audio_base_64: btoa(String.fromCharCode(...new Uint8Array(3200))),
              commit: false,
            }),
          )
          lastSend = now
        }
        if (!vad.active && !edge) {
          if (samples.length > 4800) samples.splice(0, samples.length - 4800)
          return
        }
        const commit = edge === 'end'
        if (!commit && samples.length < 1600) return
        if (ws.readyState !== 1 || ws.bufferedAmount > 64000) {
          events.fault()
          return
        }
        if (commit) {
          pending = crypto.randomUUID()
          events.end(vad.edgeTime)
        }
        lastSend = now
        const bytes = new Uint8Array(Int16Array.from(samples).buffer)
        samples = []
        ws.send(
          JSON.stringify({
            message_type: 'input_audio_chunk',
            sample_rate: 16000,
            audio_base_64: btoa(String.fromCharCode(...bytes)),
            commit,
          }),
        )
      }
      ctx.createMediaStreamSource(mic).connect(node).connect(ctx.destination)
    } catch (e) {
      stop()
      throw e
    }
  }
}

export class Azure implements Output {
  async play(text: string, lang: Lang, signal: AbortSignal, audio: () => void, start: () => void) {
    const ctx = new AudioContext()
    const stop = () => {
      if (ctx.state !== 'closed') void ctx.close()
    }
    signal.addEventListener('abort', stop, { once: true })
    try {
      await ctx.resume()
      const auth = await token('azure', signal)
      if (!/^[a-z0-9-]+$/.test(auth.region)) throw Error('Invalid region')
      const voice = lang === 'ar' ? 'ar-EG-SalmaNeural' : 'en-US-JennyNeural'
      const safe = text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
      const response = await fetch(
        'https://' + auth.region + '.tts.speech.microsoft.com/cognitiveservices/v1',
        {
          signal,
          method: 'POST',
          headers: {
            Authorization: 'Bearer ' + auth.token,
            'Content-Type': 'application/ssml+xml',
            'X-Microsoft-OutputFormat': 'raw-24khz-16bit-mono-pcm',
          },
          body:
            "<speak version='1.0' xml:lang='" +
            voice.slice(0, 5) +
            "'><voice name='" +
            voice +
            "'>" +
            safe +
            '</voice></speak>',
        },
      )
      if (!response.ok || !response.body) throw Error('Synthesis unavailable')
      const reader = response.body.getReader()
      let tail = new Uint8Array(0),
        next = 0,
        last: Promise<void> | undefined
      while (true) {
        const { value, done } = await reader.read()
        signal.throwIfAborted()
        if (done) break
        const bytes = new Uint8Array(tail.length + value.length)
        bytes.set(tail)
        bytes.set(value, tail.length)
        const pcm = new Int16Array(bytes.buffer, 0, Math.floor(bytes.length / 2))
        tail = bytes.slice(pcm.length * 2)
        if (!pcm.length) continue
        if (!last) audio()
        const buffer = ctx.createBuffer(1, pcm.length, 24000)
        buffer.copyToChannel(
          Float32Array.from(pcm, (x) => x / 32768),
          0,
        )
        const source = ctx.createBufferSource()
        source.buffer = buffer
        source.connect(ctx.destination)
        next = Math.max(next, ctx.currentTime)
        source.start(next)
        if (!last) start()
        next += buffer.duration
        last = new Promise((resolve) => {
          source.onended = () => resolve()
        })
      }
      if (!last) throw Error('Empty synthesis')
      await last
    } finally {
      signal.removeEventListener('abort', stop)
      stop()
    }
  }
}
