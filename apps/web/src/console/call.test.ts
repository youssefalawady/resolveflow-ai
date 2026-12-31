import { afterEach, describe, expect, it, vi } from 'vitest'

import { openListener, playLive } from './call'

/** A microphone and speaker whose sound the test feeds in, 0.1 s a frame. */
function fakeAudio() {
  const processor = {
    onaudioprocess: null as null | ((event: unknown) => void),
    connect: () => undefined,
    disconnect: () => undefined,
  }
  const node = { connect: () => undefined, disconnect: () => undefined }
  class FakeContext {
    sampleRate = 20480
    destination = {}
    createMediaStreamSource = () => node
    createScriptProcessor = () => processor
    close = async () => undefined
  }
  vi.stubGlobal('AudioContext', FakeContext)
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [] }) } })
  const frames = (count: number, loudness: number) => {
    for (let i = 0; i < count; i += 1)
      processor.onaudioprocess?.({ inputBuffer: { getChannelData: () => new Float32Array(2048).fill(loudness) } })
  }
  return { talk: (n: number) => frames(n, 0.3), quiet: (n: number) => frames(n, 0) }
}

afterEach(() => vi.unstubAllGlobals())

describe('Listening on a call', () => {
  it('starts recognising in the pause, before it is sure the caller finished', async () => {
    const mic = fakeAudio()
    const recognise = vi.fn(async (wav: Blob) => wav.size)
    const listener = await openListener(recognise)
    let ended = false
    const next = listener.next().then((said) => ((ended = true), said))
    mic.talk(10)
    mic.quiet(5)
    await Promise.resolve()
    expect(recognise).toHaveBeenCalledTimes(1)
    expect(ended).toBe(false)
    mic.quiet(5)
    expect(await (await next)?.heard).toBe(recognise.mock.calls[0][0].size)
    expect(recognise).toHaveBeenCalledTimes(1) // the early result is used
  })

  it('drops the early result when the caller goes on, and sends everything they said', async () => {
    const mic = fakeAudio()
    const recognise = vi.fn(async (wav: Blob) => wav.size)
    const listener = await openListener(recognise)
    const next = listener.next()
    mic.talk(10)
    mic.quiet(5)
    mic.talk(10)
    mic.quiet(10)
    const heard = await (await next)?.heard
    expect(recognise).toHaveBeenCalledTimes(2)
    expect(heard).toBe(recognise.mock.calls[1][0].size)
    expect(heard).toBeGreaterThan(recognise.mock.calls[0][0].size)
  })
})

describe('Playing a reply while it arrives', () => {
  const speaker = () => {
    const played: { at: number; samples: number[] }[] = []
    const context = {
      currentTime: 0,
      destination: {},
      createBuffer: (_: number, length: number, rate: number) => {
        const data = new Float32Array(length)
        return { duration: length / rate, getChannelData: () => data }
      },
      createBufferSource: () => {
        const source = {
          buffer: null as null | { getChannelData: () => Float32Array },
          connect: () => undefined,
          stop: () => undefined,
          onended: null,
          start: (at: number) => played.push({ at, samples: [...(source.buffer?.getChannelData() ?? [])] }),
        }
        return source
      },
    }
    return { played, context: context as unknown as AudioContext }
  }
  const stream = (...pieces: number[][]) =>
    new ReadableStream<Uint8Array>({
      start(controller) {
        for (const piece of pieces) controller.enqueue(new Uint8Array(piece))
        controller.close()
      },
    })

  it('joins samples split between two pieces and plays the pieces back to back', async () => {
    const { played, context } = speaker()
    // 16384 is 0x4000, so its bytes are 0x00 0x40; the middle sample is cut in half.
    const live = playLive(context, stream([0, 0x40, 0], [0x40, 0, 0x40]), 10)
    expect(await live.done).toBe(true)
    expect(played.flatMap((piece) => piece.samples)).toEqual([0.5, 0.5, 0.5])
    for (let i = 1; i < played.length; i += 1)
      expect(played[i].at).toBeCloseTo(played[i - 1].at + played[i - 1].samples.length / 10)
  })

  it('says when no sound came, so the whole reply can be fetched instead', async () => {
    const { context } = speaker()
    expect(await playLive(context, stream(), 24000).done).toBe(false)
  })
})
