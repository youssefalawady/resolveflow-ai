import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { Conversation } from './Conversation'
import { callTurn, deskStatus, hear, recognitionHandoff, speak, startCall } from './api'
import { openListener, type Listener } from './call'

vi.mock('./api', () => ({
  callTurn: vi.fn(), converse: vi.fn(), deskStatus: vi.fn(), hear: vi.fn(),
  recognitionHandoff: vi.fn(), sayToStaff: vi.fn(), speak: vi.fn(), startCall: vi.fn(),
}))
vi.mock('./call', () => ({ openListener: vi.fn(), ring: vi.fn().mockResolvedValue(undefined) }))

let onset: (() => void) | undefined
let mic: Listener
const state = {
  stage: 'identify' as const, said: [], fields: null, language: null,
  case_id: null, proposal_id: null, history: [],
}

beforeEach(() => {
  vi.resetAllMocks()
  localStorage.setItem('resolveflow.language', 'en')
  onset = undefined
  mic = {
    next: vi.fn(),
    pause: vi.fn(),
    resume: vi.fn((callback) => { onset = callback }),
    close: vi.fn(),
    level: () => 0,
    context: {} as AudioContext,
  }
  vi.mocked(openListener).mockResolvedValue(mic)
  vi.mocked(startCall).mockResolvedValue({
    say: 'Hello', state, case: null, handoff_ticket: 'test-ticket',
  })
  vi.mocked(speak).mockResolvedValue(null)
})

afterEach(cleanup)

it('cancels a reply on speech onset and processes the buffered caller turn', async () => {
  vi.mocked(speak).mockImplementationOnce((_text, _language, signal) => new Promise((resolve) => {
    signal?.addEventListener('abort', () => resolve(null), { once: true })
  }))
  vi.mocked(mic.next).mockResolvedValueOnce(new Blob()).mockResolvedValueOnce(null)
  vi.mocked(hear).mockResolvedValue({ text: 'My order is late', alternatives: [], language: 'en' })
  vi.mocked(callTurn).mockResolvedValue({ say: 'Which order?', state, case: null })
  render(<Conversation />)
  fireEvent.click(screen.getByRole('button', { name: /Call Mostafa/ }))
  await waitFor(() => expect(speak).toHaveBeenCalledTimes(1))
  const signal = vi.mocked(speak).mock.calls[0][2]
  expect(signal?.aborted).toBe(false)
  onset?.()
  expect(signal?.aborted).toBe(true)
  await waitFor(() => expect(callTurn).toHaveBeenCalledWith(
    'My order is late', expect.objectContaining({ stage: 'identify' }), [], null,
  ))
})

it('resets the count on success and queues staff after two consecutive failed turns', async () => {
  vi.mocked(mic.next)
    .mockResolvedValueOnce(undefined)
    .mockResolvedValueOnce(new Blob())
    .mockResolvedValueOnce(new Blob())
    .mockResolvedValueOnce(undefined)
    .mockImplementation(() => new Promise(() => {}))
  vi.mocked(hear)
    .mockResolvedValueOnce({ text: 'Mona', alternatives: [], language: 'en' })
    .mockRejectedValueOnce(new Error('ASR unavailable'))
  vi.mocked(callTurn).mockResolvedValue({ say: 'Which order?', state, case: null })
  vi.mocked(recognitionHandoff).mockResolvedValue({ case_id: 'queued-case', caller: 'desk-token' })
  vi.mocked(deskStatus).mockImplementation(() => new Promise(() => {}))
  render(<Conversation />)
  fireEvent.click(screen.getByRole('button', { name: /Call Mostafa/ }))
  await screen.findByText(/asked a staff member/)
  expect(screen.getAllByText(/Please repeat/)).toHaveLength(2)
  expect(recognitionHandoff).toHaveBeenCalledExactlyOnceWith('test-ticket', 'en', expect.anything())
  expect(deskStatus).toHaveBeenCalledWith('queued-case', 'desk-token')
})
