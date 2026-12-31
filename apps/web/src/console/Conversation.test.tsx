import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { Conversation } from './Conversation'
import { callTurn, deskStatus, type Heard, recognitionHandoff, speak, speakLive, startCall } from './api'
import { openListener, playLive, type Listener } from './call'

vi.mock('./api', () => ({
  dialogKey: () => 'resolveflow.dialog.test',
  callTurn: vi.fn(), converse: vi.fn(), deskStatus: vi.fn(), hear: vi.fn(),
  recognitionHandoff: vi.fn(), sayToStaff: vi.fn(), speak: vi.fn(), speakLive: vi.fn(), startCall: vi.fn(),
}))
vi.mock('./call', () => ({ openListener: vi.fn(), playLive: vi.fn(), ring: vi.fn().mockResolvedValue(undefined) }))

let onset: (() => void) | undefined
let mic: Listener<Heard>
const heard = (text: string) => ({ heard: Promise.resolve<Heard>({ text, alternatives: [], language: 'en' }) })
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
  vi.mocked(speakLive).mockResolvedValue(null)
})

afterEach(cleanup)

it('cancels a reply on speech onset and processes the buffered caller turn', async () => {
  vi.mocked(speak).mockImplementationOnce((_text, _language, signal) => new Promise((resolve) => {
    signal?.addEventListener('abort', () => resolve(null), { once: true })
  }))
  vi.mocked(mic.next).mockResolvedValueOnce(heard('My order is late')).mockResolvedValueOnce(null)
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
    .mockResolvedValueOnce(heard('Mona'))
    .mockImplementationOnce(async () => ({ heard: Promise.reject(new Error('ASR unavailable')) }))
    .mockResolvedValueOnce(undefined)
    .mockImplementation(() => new Promise(() => {}))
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

const liveSound = () => ({ body: new ReadableStream<Uint8Array>(), rate: 24000 })

it('stops a reply that is playing while it is made, and does not start it again', async () => {
  let finish: (heard: boolean) => void = () => undefined
  const stop = vi.fn(() => finish(true))
  vi.mocked(speakLive).mockResolvedValueOnce(liveSound())
  vi.mocked(playLive).mockReturnValueOnce({ done: new Promise((resolve) => (finish = resolve)), stop })
  mic.context = { state: 'running' } as AudioContext
  vi.mocked(mic.next).mockImplementation(() => new Promise(() => {}))
  render(<Conversation />)
  fireEvent.click(screen.getByRole('button', { name: /Call Mostafa/ }))
  await waitFor(() => expect(playLive).toHaveBeenCalledTimes(1))
  onset?.()
  expect(stop).toHaveBeenCalledTimes(1)
  await waitFor(() => expect(mic.next).toHaveBeenCalledTimes(1))
  expect(speak).not.toHaveBeenCalled()
})

it('never plays a live reply that arrives after the caller has spoken', async () => {
  let arrive: (sound: ReturnType<typeof liveSound>) => void = () => undefined
  vi.mocked(speakLive).mockImplementationOnce(() => new Promise((resolve) => (arrive = resolve)))
  mic.context = { state: 'running' } as AudioContext
  vi.mocked(mic.next).mockImplementation(() => new Promise(() => {}))
  render(<Conversation />)
  fireEvent.click(screen.getByRole('button', { name: /Call Mostafa/ }))
  await waitFor(() => expect(speakLive).toHaveBeenCalledTimes(1))
  onset?.()
  arrive(liveSound())
  await waitFor(() => expect(mic.next).toHaveBeenCalledTimes(1))
  expect(playLive).not.toHaveBeenCalled()
  expect(speak).not.toHaveBeenCalled()
})
