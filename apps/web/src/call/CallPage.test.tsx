import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import CallPage from './CallPage'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

it('requires consent for each provider configuration and switches direction', () => {
  render(<CallPage />)
  const [live, , consent] = screen.getAllByRole('checkbox')
  const start = screen.getByRole('button', { name: 'Start call' })
  expect(start).toBeDisabled()
  fireEvent.click(consent)
  expect(start).toBeEnabled()
  fireEvent.click(live)
  expect(start).toBeDisabled()
  fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: 'ar' } })
  expect(screen.getByRole('main')).toHaveAttribute('dir', 'rtl')
  expect(screen.getByRole('button', { name: 'ابدأ المكالمة' })).toBeDisabled()
})

it('runs typed corrections without microphone traffic and stops on pagehide', async () => {
  const network = vi.fn()
  vi.stubGlobal('fetch', network)
  render(<CallPage />)
  fireEvent.click(screen.getAllByRole('checkbox')[2])
  fireEvent.click(screen.getByText('Start call'))
  const send = (value: string) => {
    fireEvent.change(screen.getByRole('textbox'), { target: { value } })
    fireEvent.click(screen.getByText('Send turn'))
  }
  send('My delivery 4219 is late')
  await screen.findByText(/Order four.*nine/)
  send('no 4217')
  await screen.findByText(/Order four.*seven/)
  expect(network).not.toHaveBeenCalled()
  fireEvent(window, new Event('pagehide'))
  await waitFor(() => expect(screen.getByText('Send turn')).toBeDisabled())
})
