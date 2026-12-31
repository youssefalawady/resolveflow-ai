import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { CallMe } from './CallMe'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

it('stays hidden while the phone line is closed', async () => {
  const asked = vi.fn(async () => new Response('', { status: 500 }))
  vi.stubGlobal('fetch', asked)
  render(<CallMe />)
  await vi.waitFor(() => expect(asked).toHaveBeenCalled())
  expect(screen.queryByRole('textbox')).toBeNull()
})

it('asks for a call to the number written, and says when it is not a mobile', async () => {
  const sent: string[] = []
  const replies = [answer({ detail: 'bad_number' }, 422), answer({ calling: true }, 202)]
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    if (url === '/phone/status') return answer({ ready: true })
    sent.push(String(init?.body))
    return replies.shift()
  })
  render(<CallMe />)
  const input = await screen.findByRole('textbox')
  fireEvent.change(input, { target: { value: '123' } })
  fireEvent.click(screen.getByRole('button'))
  expect((await screen.findByRole('status')).textContent).toContain('01012345678')
  fireEvent.change(input, { target: { value: '01012345678' } })
  fireEvent.click(screen.getByRole('button'))
  await vi.waitFor(() => expect(screen.getByRole('status').textContent).toContain('+1'))
  expect(sent[1]).toBe('{"number":"01012345678"}')
})
