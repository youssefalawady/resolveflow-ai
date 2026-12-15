import { MemoryAudioCapture } from './audio'
import * as providers from './providers'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { VoiceLab } from './VoiceLab'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('VoiceLab', () => {
  it('requires consent and exposes provider configuration without secrets', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          providers: [
            { provider: 'azure', configured: false, secret_exposed: false },
            { provider: 'elevenlabs', configured: true, secret_exposed: false },
          ],
          audio_retention: 'memory-only',
        }),
        { status: 200 },
      ),
    )

    render(<VoiceLab />)

    expect(screen.getByRole('button', { name: 'Start recording' })).toBeDisabled()
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Run Azure.*needs local key/ })).toBeDisabled()
    })
    expect(screen.queryByText(/secret/i)).not.toBeInTheDocument()
  })

  it('creates a structured handoff after two failed recognition attempts', () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ providers: [] }), { status: 200 }),
    )
    render(<VoiceLab />)

    fireEvent.click(screen.getByRole('button', { name: /Mark recognition attempt failed \(0\/2\)/ }))
    fireEvent.click(screen.getByRole('button', { name: /Mark recognition attempt failed \(1\/2\)/ }))

    const event = screen.getByLabelText('Structured handoff event')
    expect(event).toHaveTextContent('human_handoff_requested')
    expect(event).toHaveTextContent('recognition_failed_twice')
    expect(event).toHaveTextContent('"attempt_count": 2')
  })
})

it('keeps both attempts across case changes even when Azure fails', async () => {
  const pcm16 = new Int16Array([1, 2])
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({
    providers: ['azure', 'elevenlabs'].map(provider => ({ provider, configured: true })),
  })))
  vi.spyOn(MemoryAudioCapture.prototype, 'start').mockResolvedValue(undefined)
  vi.spyOn(MemoryAudioCapture.prototype, 'stop').mockResolvedValue({ pcm16, playbackUrl: 'blob:test', durationMs: 1 })
  const azure = vi.spyOn(providers, 'runAzure').mockRejectedValue(new Error('sensitive detail'))
  const eleven = vi.spyOn(providers, 'runElevenLabs').mockResolvedValue({
    provider: 'elevenlabs', transcript: 'test', updates: [], wordErrorRate: 1,
    criticalFieldAccuracy: 0, partialLatencyMs: null, finalLatencyMs: 12,
  })
  const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:export')
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  render(<VoiceLab />)
  fireEvent.click(screen.getByRole('checkbox'))
  fireEvent.click(screen.getByText('Start recording'))
  fireEvent.click(await screen.findByText('Stop recording'))
  const both = screen.getByText('Run Both Providers')
  await waitFor(() => expect(both).toBeEnabled())
  fireEvent.click(both)
  await screen.findByText('test')
  expect(azure.mock.calls[0][0]).toBe(pcm16)
  expect(eleven.mock.calls[0][0]).toBe(pcm16)
  fireEvent.change(screen.getByRole('combobox'), { target: { value: 'correction' } })
  fireEvent.click(screen.getByText(/Export all/))
  const raw = await (create.mock.calls[0][0] as Blob).text()
  expect(raw).not.toMatch(/pcm16|playbackUrl|sensitive detail/)
  const { attempts } = JSON.parse(raw)
  expect(attempts).toHaveLength(2)
  expect(attempts[0].failure).toBeTruthy()
  expect(attempts[0].clipId).toBe(attempts[1].clipId)
  expect(attempts[0].attemptId).not.toBe(attempts[1].attemptId)
})

it('verifies token issuance without exposing tokens or upstream errors', async () => {
  vi.spyOn(globalThis, 'fetch')
    .mockResolvedValueOnce(new Response(JSON.stringify({
      providers: ['azure', 'elevenlabs'].map(provider => ({ provider, configured: true })),
    })))
    .mockResolvedValueOnce(new Response(JSON.stringify({ token: 'test-only-token' })))
    .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'private (401)' }), { status: 502 }))
  render(<VoiceLab />)
  await screen.findAllByText('configured')
  fireEvent.click(screen.getByText('Verify authentication'))
  await screen.findByText(/azure token issued.*elevenlabs.*Access denied/)
  expect(document.body.textContent).not.toMatch(/test-only-token|private/)
})

it('cancels browser speech and records a simulated interruption', async () => {
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{"providers":[]}'))
  const cancel = vi.fn()
  const speak = vi.fn()
  vi.stubGlobal('speechSynthesis', { cancel, speak })
  vi.stubGlobal('SpeechSynthesisUtterance', class {})
  render(<VoiceLab />)
  fireEvent.click(screen.getByText('Play browser reply'))
  expect(speak).toHaveBeenCalledOnce()
  cancel.mockClear()
  fireEvent.click(screen.getByText('Simulate interruption'))
  expect(cancel).toHaveBeenCalledOnce()
  await screen.findByText(/simulated interruption/)
})
