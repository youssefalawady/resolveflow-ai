import { afterEach, expect, it, vi } from 'vitest'
import { MemoryAudioCapture } from './audio'

afterEach(() => vi.unstubAllGlobals())

function microphone() {
  const stop = vi.fn()
  const getUserMedia = vi.fn().mockResolvedValue({ getTracks: () => [{ stop }] })
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } })
  return stop
}

it('releases the microphone if the worklet fails to load', async () => {
  const stop = microphone()
  const close = vi.fn()
  vi.stubGlobal('AudioContext', class {
    audioWorklet = { addModule: vi.fn().mockRejectedValue(new Error('offline')) }
    close = close
  })
  await expect(new MemoryAudioCapture().start()).rejects.toThrow('offline')
  expect(stop).toHaveBeenCalledOnce()
  expect(close).toHaveBeenCalledOnce()
})

it('stops a late permission grant after the lab closes', async () => {
  const stop = microphone()
  const capture = new MemoryAudioCapture()
  const started = capture.start()
  capture.dispose()
  await expect(started).rejects.toThrow('cancelled')
  expect(stop).toHaveBeenCalledOnce()
})
