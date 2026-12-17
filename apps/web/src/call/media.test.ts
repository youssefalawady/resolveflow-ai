import { afterEach, expect, it, vi } from 'vitest'
import { Azure, Scribe, type Events } from './media'

const stop = vi.fn()
const start = vi.fn()
const release = vi.fn()
class Context {
  sampleRate = 16000
  currentTime = 0
  state = 'running'
  close() {
    this.state = 'closed'
    release()
  }
  resume() {
    return Promise.resolve()
  }
  audioWorklet = { addModule: vi.fn() }
  createMediaStreamSource() {
    return { connect: (n: unknown) => n }
  }
  createBuffer() {
    return { duration: 0.01, copyToChannel: vi.fn() }
  }
  createBufferSource() {
    return {
      connect: vi.fn(),
      onended: () => {},
      start() {
        start()
        queueMicrotask(() => this.onended())
      },
    }
  }
}
afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})
function doubles() {
  vi.stubGlobal('AudioContext', Context)
  const mic = { getAudioTracks: () => [], getTracks: () => [{ stop }] }
  const getUserMedia = vi.fn(async () => mic)
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } })
  const fetcher = vi
    .fn()
    .mockResolvedValue({ ok: true, json: async () => ({ token: 'short', region: 'eastus' }) })
  vi.stubGlobal('fetch', fetcher)
  return { fetcher, getUserMedia, mic }
}
const events = (): Events => ({
  onset: vi.fn(),
  end: vi.fn(),
  partial: vi.fn(),
  final: vi.fn(),
  fault: vi.fn(),
})
it('closes a late microphone permission grant before sending anything', async () => {
  const { getUserMedia, mic, fetcher } = doubles()
  let allow!: () => void
  getUserMedia.mockReturnValueOnce(
    new Promise((resolve) => {
      allow = () => resolve(mic)
    }),
  )
  const s = new Scribe()
  const open = s.open(events(), new AbortController().signal)
  await vi.waitFor(() => expect(getUserMedia).toHaveBeenCalled())
  s.close()
  allow()
  await expect(open).rejects.toThrow()
  expect(stop).toHaveBeenCalledOnce()
  expect(fetcher).not.toHaveBeenCalled()
})
it('streams manual PCM commits and emits a single final with cleanup', async () => {
  doubles()
  let frame!: (e: { data: Float32Array }) => void
  let emit!: (message_type: string) => void
  const close = vi.fn(),
    send = vi.fn()
  vi.stubGlobal(
    'AudioWorkletNode',
    class {
      port = {
        set onmessage(fn: typeof frame) {
          frame = fn
        },
      }
      connect() {}
      disconnect() {}
    },
  )
  vi.stubGlobal(
    'WebSocket',
    class {
      readyState = 1
      bufferedAmount = 0
      send = send
      close = close
      onmessage!: (e: { data: string }) => void
      constructor() {
        emit = (message_type) =>
          this.onmessage({ data: JSON.stringify({ message_type, text: 'late 4217' }) })
        queueMicrotask(() => emit('session_started'))
      }
    },
  )
  const e = events()
  const s = new Scribe()
  await s.open(e, new AbortController().signal)
  for (let i = 0; i < 30; i++) frame({ data: new Float32Array(128).fill(0.12) })
  emit('partial_transcript')
  for (let i = 0; i < 80; i++) frame({ data: new Float32Array(128) })
  expect(JSON.parse(send.mock.calls.at(-1)![0])).toMatchObject({ commit: true, sample_rate: 16000 })
  emit('committed_transcript')
  emit('committed_transcript')
  expect(e.final).toHaveBeenCalledOnce()
  expect(e.partial).toHaveBeenCalledOnce()
  expect(e.end).toHaveBeenCalledOnce()
  s.close()
  expect(close).toHaveBeenCalledOnce()
  expect(stop).toHaveBeenCalledOnce()
})
it.each(['ar', 'en'] as const)('streams Azure %s audio with escaped input', async (lang) => {
  const { fetcher } = doubles()
  fetcher
    .mockResolvedValueOnce({ ok: true, json: async () => ({ token: 'short', region: 'eastus' }) })
    .mockResolvedValueOnce(new Response(new Uint8Array([1, 2, 3, 4])))
  const audio = vi.fn(),
    playing = vi.fn()
  await new Azure().play('<test>', lang, new AbortController().signal, audio, playing)
  expect(fetcher.mock.calls[1][1].body).toContain('&lt;test&gt;')
  expect(fetcher.mock.calls[1][1].body).toContain(lang === 'ar' ? 'SalmaNeural' : 'JennyNeural')
  expect(audio).toHaveBeenCalledOnce()
  expect(playing).toHaveBeenCalledOnce()
  expect(start).toHaveBeenCalledOnce()
  expect(release).toHaveBeenCalledOnce()
})
it('never schedules stale synthesis after cancellation', async () => {
  const { fetcher } = doubles()
  const abort = new AbortController()
  fetcher
    .mockResolvedValueOnce({ ok: true, json: async () => ({ token: 'short', region: 'eastus' }) })
    .mockImplementationOnce(() => {
      abort.abort()
      return new Response(new Uint8Array([1, 2]))
    })
  await expect(new Azure().play('hello', 'en', abort.signal, vi.fn(), vi.fn())).rejects.toThrow()
  expect(start).not.toHaveBeenCalled()
  expect(release).toHaveBeenCalledOnce()
})
