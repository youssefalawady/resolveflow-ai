import { useEffect, useState } from 'react'

import {
  caseDetail,
  listCases,
  money,
  staffAction,
  STAFF_ID,
  type AgentStatus,
  type CaseDetail,
  type CaseRow,
  type TimelineEntry,
} from './api'

const POLL_MS = 1500

const PATH = ['INTAKE', 'INVESTIGATE', 'RECONCILE', 'PROPOSE', 'AWAITING_AGREEMENT', 'EXECUTE', 'RESOLVED']

const AGENTS: Record<string, { name: string; job: string; icon: string }> = {
  coordinator: { name: 'Coordinator', job: 'Plans which agents investigate', icon: '🧭' },
  order_investigator: { name: 'Order investigator', job: 'Order and delivery records', icon: '📦' },
  warehouse: { name: 'Warehouse', job: 'Stock for a replacement', icon: '🏬' },
  finance: { name: 'Finance', job: 'Payments and refunds', icon: '💳' },
  policy_checker: { name: 'Policy checker', job: 'Re-reads the policy decision', icon: '📜' },
  escalation: { name: 'Escalation', job: 'Hand-off note for staff', icon: '🙋' },
  reconciler: { name: 'Reconciler', job: 'Compares all findings', icon: '⚖️' },
}

function usePolling<T>(load: () => Promise<T>, deps: unknown[]): [T | null, string | null] {
  const [value, setValue] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    const tick = () =>
      load()
        .then((next) => {
          if (alive) {
            setValue(next)
            setError(null)
          }
        })
        .catch((e: Error) => alive && setError(e.message))
    void tick()
    const timer = setInterval(tick, POLL_MS)
    return () => {
      alive = false
      clearInterval(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  return [value, error]
}

function since(iso: string): string {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000))
  if (seconds < 60) return `${seconds}s ago`
  if (seconds < 3600) return `${Math.round(seconds / 60)}m ago`
  return new Date(iso).toLocaleString()
}

function stateClass(state: string): string {
  if (state === 'RESOLVED') return 'state state--ok'
  if (state === 'ESCALATED') return 'state state--warn'
  if (state === 'AWAITING_AGREEMENT') return 'state state--wait'
  return 'state'
}

function CaseList({
  cases,
  selected,
  onSelect,
}: {
  cases: CaseRow[]
  selected: string | null
  onSelect: (id: string) => void
}) {
  if (!cases.length) return <p className="muted">No cases yet. Start a conversation.</p>
  return (
    <ul className="case-list">
      {cases.map((row) => (
        <li key={row.case_id}>
          <button
            className={row.case_id === selected ? 'case-row case-row--on' : 'case-row'}
            onClick={() => onSelect(row.case_id)}
          >
            <span className="case-row__top">
              <strong>{row.order_number ?? row.case_number.slice(0, 12)}</strong>
              <span className={stateClass(row.state)}>{row.state}</span>
            </span>
            <span className="case-row__sub">
              {row.issue_type ?? '—'} · {row.customer ?? 'customer'} · {since(row.created_at)}
            </span>
            {row.agents_planned > 0 && (
              <span className="meter" aria-label="agents finished">
                <span style={{ width: `${(100 * row.agents_done) / row.agents_planned}%` }} />
                <em>
                  agents {row.agents_done}/{row.agents_planned}
                </em>
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  )
}

function Pipeline({ state }: { state: string }) {
  const at = PATH.indexOf(state)
  return (
    <ol className="pipeline">
      {PATH.map((step, index) => (
        <li
          key={step}
          className={
            state === 'ESCALATED'
              ? 'pipe'
              : index < at
                ? 'pipe pipe--done'
                : index === at
                  ? 'pipe pipe--now'
                  : 'pipe'
          }
        >
          {step.replace('_', ' ')}
        </li>
      ))}
      {state === 'ESCALATED' && <li className="pipe pipe--escalated">ESCALATED → staff</li>}
    </ol>
  )
}

function AgentCard({ agent }: { agent: AgentStatus }) {
  const info = AGENTS[agent.role] ?? { name: agent.role, job: '', icon: '🤖' }
  return (
    <article className={`agent agent--${agent.status}`}>
      <header>
        <span className="agent__icon" aria-hidden="true">
          {info.icon}
        </span>
        <div>
          <strong>{info.name}</strong>
          <small>{info.job}</small>
        </div>
        <span className="agent__status">
          {agent.status === 'planned' ? (
            <>
              <span className="spinner" aria-hidden="true" /> working
            </>
          ) : agent.status === 'done' ? (
            '✓ done'
          ) : (
            '✕ failed'
          )}
        </span>
      </header>
      {agent.summary && <p>{agent.summary}</p>}
      {agent.failure && <p className="bad">{agent.failure}</p>}
      {agent.recommended_remedy && (
        <p className="hint">
          Suggests: <b>{agent.recommended_remedy}</b> <em>(advisory, policy decides)</em>
        </p>
      )}
      {agent.missing_evidence.length > 0 && (
        <p className="hint">Missing: {agent.missing_evidence.join('; ')}</p>
      )}
      {agent.conflicts.length > 0 && <p className="bad">Conflicts: {agent.conflicts.join('; ')}</p>}
    </article>
  )
}

function describe(entry: TimelineEntry): string {
  const d = entry.detail as Record<string, unknown>
  switch (entry.event_type) {
    case 'complaint.submitted':
      return 'Customer confirmed the complaint'
    case 'case.transitioned':
      return `${d.from} → ${d.to}${d.reason ? ` (${d.reason})` : ''}`
    case 'case.policy_evaluated':
    case 'case.policy_rechecked':
      return `Policy: ${d.eligible ? 'eligible' : 'not eligible'} · ${(d.reason_codes as string[] | undefined)?.join(', ') ?? ''}${
        (d.permitted_remedies as string[] | undefined)?.length
          ? ` · allows ${(d.permitted_remedies as string[]).join(', ')}`
          : ''
      }`
    case 'case.proposals':
      return `Offered: ${((d.proposals as { remedy: string; amount_minor: number; currency: string }[]) ?? [])
        .map((p) => `${p.remedy}${p.amount_minor ? ` ${money(p.amount_minor, p.currency)}` : ''}`)
        .join(', ')}`
    case 'case.agreement':
      return 'Customer said yes to an offer'
    case 'agent.plan':
      return `Plan round ${d.round}: ${(d.roles as string[]).join(', ')}. ${d.reason ?? ''}`
    case 'agent.finding':
      return String(d.summary ?? 'Finding recorded')
    case 'agent.reconciled':
      return d.escalate ? `Findings conflict: escalate (${d.reason})` : 'Findings agree, no escalation'
    case 'agent.role_failed':
      return `Agent failed: ${d.error ?? ''}`
    default:
      if (entry.event_type.startsWith('action.'))
        return `${d.action_type ?? 'action'}: ${d.state ?? entry.event_type} (attempt ${d.attempt_no ?? 1})`
      if (entry.event_type.startsWith('staff.')) return `${entry.event_type.slice(6)} by ${entry.actor_id}`
      return entry.event_type
  }
}

function actorLabel(entry: TimelineEntry): string {
  if (entry.actor_type === 'agent') return AGENTS[entry.actor_id]?.name ?? entry.actor_id
  if (entry.actor_type === 'customer') return 'Customer'
  if (entry.actor_type === 'staff') return `Staff · ${entry.actor_id}`
  return entry.actor_id === 'action-executor' ? 'Departments' : 'Workflow'
}

function Timeline({ entries }: { entries: TimelineEntry[] }) {
  // Newest first. The newest entry flashes; its key changes when another arrives.
  const newest = entries.length ? entries[entries.length - 1].sequence : -1
  return (
    <ol className="timeline">
      {[...entries].reverse().map((entry) => (
        <li
          key={entry.sequence === newest ? `new-${entry.sequence}` : entry.sequence}
          className={`tl tl--${entry.actor_type}${entry.sequence === newest ? ' tl--new' : ''}`}
        >
          <span className="tl__who">{actorLabel(entry)}</span>
          <span className="tl__what">{describe(entry)}</span>
          <time>{new Date(entry.occurred_at).toLocaleTimeString()}</time>
        </li>
      ))}
    </ol>
  )
}

function StaffDesk({ detail, onDone }: { detail: CaseDetail; onDone: () => void }) {
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  if (detail.state !== 'ESCALATED') return null
  const mine = detail.claim.claimed_by === STAFF_ID
  const run = (action: 'claim' | 'release' | 'close', body: Record<string, unknown> = {}) =>
    staffAction(detail.case_id, action, body)
      .then(() => {
        setError(null)
        setNote('')
        onDone()
      })
      .catch((e: Error) => setError(e.message))
  return (
    <section className="card">
      <h3>Staff desk</h3>
      {detail.handoff_note && <p className="handoff">{detail.handoff_note}</p>}
      {detail.claim.closed_by ? (
        <p className="muted">
          Closed by {detail.claim.closed_by}: {detail.claim.resolution}
        </p>
      ) : (
        <>
          <p className="muted">
            {detail.claim.claimed_by ? `Claimed by ${detail.claim.claimed_by}` : 'Nobody has it yet.'}
          </p>
          <div className="row">
            {!mine && <button onClick={() => void run('claim')}>Claim</button>}
            {mine && (
              <>
                <input
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="Note (required)"
                  aria-label="Staff note"
                />
                <button disabled={!note.trim()} onClick={() => void run('release', { note })}>
                  Release
                </button>
                <button
                  disabled={!note.trim()}
                  onClick={() => void run('close', { resolution: 'resolved_by_staff', note })}
                >
                  Close
                </button>
              </>
            )}
          </div>
        </>
      )}
      {error && <p className="bad">{error}</p>}
    </section>
  )
}

export function CaseView({ caseId }: { caseId: string }) {
  const [nonce, setNonce] = useState(0)
  const [detail, error] = usePolling(() => caseDetail(caseId), [caseId, nonce])
  if (error && !detail) return <p className="bad">{error}</p>
  if (!detail) return <p className="muted">Loading…</p>
  const working = detail.agents.some((a) => a.status === 'planned')
  return (
    <div className="case-view">
      <header className="case-view__head">
        <div>
          <p className="eyebrow">Case {detail.case_number.slice(0, 18)}</p>
          <h2>
            {detail.order_number ?? 'No order'} · {detail.item ?? detail.issue_type ?? ''}
          </h2>
          <p className="muted">
            {detail.customer ?? 'Customer'} · {detail.issue_type}
            {detail.quantity ? ` · quantity ${detail.quantity}` : ''} · {detail.language}
          </p>
        </div>
        <span className={stateClass(detail.state)}>{detail.state}</span>
      </header>
      <Pipeline state={detail.state} />
      {detail.description && <blockquote dir="auto">{detail.description}</blockquote>}
      <div className="grid2">
        <section className="card">
          <h3>Policy decision <small>deterministic code</small></h3>
          {detail.decision ? (
            <>
              <p>
                <span className={detail.decision.eligible ? 'good' : 'bad'}>
                  {detail.decision.eligible ? 'Eligible' : 'Not eligible'}
                </span>{' '}
                · {detail.decision.reason_codes?.join(', ')}
              </p>
              {detail.offers.length > 0 && (
                <ul className="offers">
                  {detail.offers.map((offer, i) => (
                    <li key={i}>
                      <b>{offer.remedy}</b>
                      {offer.amount_minor ? ` · ${money(offer.amount_minor, offer.currency)}` : ''}
                      {offer.quantity ? ` · qty ${offer.quantity}` : ''}
                      {offer.destination_masked ? ` · ${offer.destination_masked}` : ''}
                    </li>
                  ))}
                </ul>
              )}
            </>
          ) : (
            <p className="muted">Not decided yet.</p>
          )}
        </section>
        <section className="card">
          <h3>Agent review {working && <span className="spinner" aria-label="agents working" />}</h3>
          {detail.reconciliation ? (
            <p className={detail.reconciliation.escalate ? 'bad' : 'good'}>
              {detail.reconciliation.escalate
                ? `Escalate: ${detail.reconciliation.reason}`
                : 'Findings reconciled, no conflict'}
            </p>
          ) : (
            <p className="muted">{detail.agents.length ? 'Agents are investigating…' : 'Not started.'}</p>
          )}
          <p className="muted small">Agents read records only. They cannot move money or change the case.</p>
        </section>
      </div>
      {detail.agents.length > 0 && (
        <div className="agents">
          {detail.agents.map((agent) => (
            <AgentCard key={agent.role} agent={agent} />
          ))}
        </div>
      )}
      <StaffDesk detail={detail} onDone={() => setNonce((n) => n + 1)} />
      <section className="card">
        <h3>Live timeline</h3>
        <Timeline entries={detail.timeline} />
      </section>
    </div>
  )
}

export function Operations({ focus, live = false }: { focus?: string | null; live?: boolean }) {
  const [cases, error] = usePolling(listCases, [])
  const [selected, setSelected] = useState<string | null>(null)
  const chosen = live ? (focus ?? null) : (selected ?? cases?.[0]?.case_id ?? null)
  return (
    <div className="ops">
      {!live && (
        <aside className="panel ops__list">
          <header className="panel__head">
            <div>
              <p className="eyebrow">Operations</p>
              <h2>All cases</h2>
            </div>
            <span className="live">● live</span>
          </header>
          {error && <p className="bad">API: {error}</p>}
          <CaseList cases={cases ?? []} selected={chosen} onSelect={setSelected} />
        </aside>
      )}
      <section className="panel ops__detail">
        {chosen ? (
          <CaseView caseId={chosen} />
        ) : (
          <div className="empty">
            <p className="eyebrow">Waiting</p>
            <h2>No case yet</h2>
            <p className="muted">
              The case appears here as soon as the customer confirms the complaint. Then watch the
              policy decide and the agents investigate live.
            </p>
          </div>
        )}
      </section>
    </div>
  )
}
