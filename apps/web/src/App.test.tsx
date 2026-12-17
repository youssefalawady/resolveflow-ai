import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from './App'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const CASE = {
  case_id: 'c-1',
  case_number: 'CASE-123456',
  state: 'AWAITING_AGREEMENT',
  language: 'ar',
  order_number: 'ORD-4572',
  issue_type: 'damaged',
  item: 'Electric kettle (pro)',
  quantity: 1,
  reason: null,
  priority: 'normal',
  handoff_note: null,
  customer: 'Demo customer',
  description: 'الكاتل وصلني مكسور',
  decision: { eligible: true, reason_codes: ['REMEDY_ELIGIBLE'], permitted_remedies: ['refund'] },
  offers: [{ remedy: 'refund', amount_minor: 90000, currency: 'EGP', quantity: 1, destination_masked: 'Visa **** 4417' }],
  agents: [
    { role: 'order_investigator', status: 'done', summary: 'Delivered with carrier damage.', missing_evidence: [], conflicts: [], recommended_remedy: 'refund', failure: null },
    { role: 'warehouse', status: 'planned', summary: null, missing_evidence: [], conflicts: [], recommended_remedy: null, failure: null },
  ],
  reconciliation: null,
  claim: { claimed_by: null, lease_expires_at: null, closed_by: null, resolution: null },
  timeline: [
    { sequence: 1, event_type: 'agent.plan', actor_type: 'agent', actor_id: 'coordinator', occurred_at: '2026-12-17T10:00:00Z', detail: { round: 0, roles: ['order_investigator', 'warehouse'], reason: 'Check delivery.' } },
  ],
}

function route(url: string, init?: RequestInit): Response {
  if (url.startsWith('/api/health')) return json({ status: 'ok' })
  if (url.startsWith('/api/staff/cases?')) {
    return json({ items: [{ ...CASE, created_at: '2026-12-17T10:00:00Z', updated_at: '2026-12-17T10:00:00Z', agents_done: 1, agents_planned: 2 }] })
  }
  if (url.startsWith('/api/staff/cases/')) return json(CASE)
  if (url === '/api/complaints/conversation') {
    const body = JSON.parse(String(init?.body)) as { text: string }
    return json({
      state: { stage: 'choose', said: [body.text], fields: null, language: 'ar', case_id: 'c-1', proposal_id: null, history: [] },
      say: 'سجّلنا شكوتك. تحب نرجّعلك 900 جنيه؟',
      case: { case_id: 'c-1', state: 'AWAITING_AGREEMENT', state_version: 5 },
    })
  }
  return json({ detail: 'not found' }, 404)
}

afterEach(() => {
  vi.restoreAllMocks()
  window.history.pushState(null, '', '/')
})

describe('App', () => {
  it('runs a conversation and shows the case it opened with its agents', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) =>
      route(String(input), init),
    )
    render(<App />)
    expect(screen.getByText(/قولّي إيه المشكلة/)).toBeVisible()
    fireEvent.click(screen.getByLabelText(/صوت/)) // no audio in tests
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'الكاتل وصلني مكسور' } })
    fireEvent.click(screen.getByRole('button', { name: 'إرسال' }))
    expect(await screen.findByText('سجّلنا شكوتك. تحب نرجّعلك 900 جنيه؟')).toBeVisible()
    expect(await screen.findByText('Delivered with carrier damage.')).toBeVisible()
    expect(screen.getByText(/working/)).toBeVisible()
    expect(screen.getByText(/900 EGP/)).toBeVisible()
    expect(screen.getByText(/Plan round 0: order_investigator, warehouse/)).toBeVisible()
  })

  it('lists every case on the operations page', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) =>
      route(String(input), init),
    )
    window.history.pushState(null, '', '/cases')
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'All cases' })).toBeVisible()
    await waitFor(() => expect(screen.getAllByText('ORD-4572').length).toBeGreaterThan(0))
    expect(screen.getByText('agents 1/2')).toBeVisible()
  })
})
