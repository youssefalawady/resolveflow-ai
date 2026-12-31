import { useState } from 'react'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { OwnerDetails } from './OwnerDetails'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

it('saves what Mostafa asks the owner, and does not show it again', async () => {
  const sent: string[] = []
  vi.stubGlobal('fetch', async (_: string, init?: RequestInit) => {
    if (init?.method === 'PUT') sent.push(String(init.body))
    return new Response(JSON.stringify({ saved: init?.method === 'PUT' }))
  })
  function Page() {
    const [saved, setSaved] = useState(false)
    return <OwnerDetails saved={saved} onSaved={() => setSaved(true)} />
  }
  render(<Page />)
  fireEvent.change(await screen.findByPlaceholderText('01012345678'), { target: { value: '01112345678' } })
  fireEvent.click(screen.getByRole('button'))
  await vi.waitFor(() => expect(screen.queryByPlaceholderText('01012345678')).toBeNull())
  expect(sent).toEqual(['{"mobile":"01112345678"}'])
  expect(document.body.textContent).not.toContain('5678')
})
