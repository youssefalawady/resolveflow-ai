import { useState } from 'react'

import {
  caseDetail,
  listCases,
  money,
  type AgentStatus,
  type CaseRow,
  type TimelineEntry,
} from './api'
import { ISSUES, label, locale, product, REMEDIES, STATES, t, type Text } from './language'
import { since, usePolling } from './polling'
import { StaffDesk } from './StaffDesk'

const PATH = ['INTAKE', 'INVESTIGATE', 'RECONCILE', 'PROPOSE', 'AWAITING_AGREEMENT', 'EXECUTE', 'RESOLVED']

const AGENTS: Record<string, { name: Text; job: Text; icon: string }> = {
  coordinator: { name: ['Coordinator', 'المنسّق'], job: ['Plans which agents investigate', 'بيحدد مين من الـagents يحقّق'], icon: '🧭' },
  order_investigator: { name: ['Order investigator', 'محقق الأوردرات'], job: ['Order and delivery records', 'بيانات الأوردر والتوصيل'], icon: '📦' },
  warehouse: { name: ['Warehouse', 'المخزن'], job: ['Stock for a replacement', 'هل فيه بديل متاح'], icon: '🏬' },
  finance: { name: ['Finance', 'المالية'], job: ['Payments and refunds', 'المدفوعات والاسترجاع'], icon: '💳' },
  policy_checker: { name: ['Policy checker', 'مراجع السياسة'], job: ['Re-reads the policy decision', 'بيراجع قرار السياسة'], icon: '📜' },
  escalation: { name: ['Escalation', 'التصعيد'], job: ['Hand-off note for staff', 'بيكتب ملخص للموظف'], icon: '🙋' },
  reconciler: { name: ['Reconciler', 'المطابق'], job: ['Compares all findings', 'بيقارن كل النتايج'], icon: '⚖️' },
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
  if (!cases.length) return <p className="muted">{t('No cases yet. Start a conversation.', 'مفيش شكاوى لسه. ابدأ محادثة.')}</p>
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
              <span className={stateClass(row.state)}>{label(STATES, row.state)}</span>
            </span>
            <span className="case-row__sub">
              {label(ISSUES, row.issue_type) || '—'} · <bdi>{row.customer ?? t('customer', 'عميل')}</bdi> · {since(row.created_at)}
            </span>
            {row.agents_planned > 0 && (
              <span className="meter" aria-label={t('agents finished', 'الـagents اللي خلصوا')}>
                <span style={{ width: `${(100 * row.agents_done) / row.agents_planned}%` }} />
                <em>
                  {t('agents', 'الـagents')} {row.agents_done}/{row.agents_planned}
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
          {label(STATES, step)}
        </li>
      ))}
      {state === 'ESCALATED' && <li className="pipe pipe--escalated">{t('ESCALATED → staff', 'اتحوّلت لموظف')}</li>}
    </ol>
  )
}

function AgentCard({ agent }: { agent: AgentStatus }) {
  const info = AGENTS[agent.role] ?? { name: [agent.role, agent.role], job: ['', ''], icon: '🤖' }
  return (
    <article className={`agent agent--${agent.status}`}>
      <header>
        <span className="agent__icon" aria-hidden="true">
          {info.icon}
        </span>
        <div>
          <strong>{t(...info.name)}</strong>
          <small>{t(...info.job)}</small>
        </div>
        <span className="agent__status">
          {agent.status === 'planned' ? (
            <>
              <span className="spinner" aria-hidden="true" /> {t('working', 'شغّال')}
            </>
          ) : agent.status === 'done' ? (
            t('✓ done', '✓ خلص')
          ) : (
            t('✕ failed', '✕ فشل')
          )}
        </span>
      </header>
      {agent.summary && <p dir="auto">{agent.summary}</p>}
      {agent.failure && <p className="bad">{agent.failure}</p>}
      {agent.recommended_remedy && (
        <p className="hint">
          {t('Suggests', 'بيقترح')}: <b>{label(REMEDIES, agent.recommended_remedy)}</b>{' '}
          <em>({t('advisory, policy decides', 'مجرد رأي، السياسة هي اللي بتقرر')})</em>
        </p>
      )}
      {agent.missing_evidence.length > 0 && (
        <p className="hint">{t('Missing', 'ناقص')}: {agent.missing_evidence.join('; ')}</p>
      )}
      {agent.conflicts.length > 0 && <p className="bad">{t('Conflicts', 'تعارض')}: {agent.conflicts.join('; ')}</p>}
    </article>
  )
}

const STAFF_EVENTS: Record<string, Text> = {
  claimed: ['claimed', 'استلمها'],
  released: ['released', 'رجّعها'],
  closed: ['closed', 'قفلها'],
}

const agentName = (role: string) => (AGENTS[role] ? t(...AGENTS[role].name) : role)

function describe(entry: TimelineEntry): string {
  const d = entry.detail as Record<string, unknown>
  switch (entry.event_type) {
    case 'complaint.submitted':
      return t('Customer confirmed the complaint', 'العميل أكّد الشكوى')
    case 'case.transitioned':
      return `${label(STATES, String(d.from))} → ${label(STATES, String(d.to))}${d.reason ? ` (${d.reason})` : ''}`
    case 'case.policy_evaluated':
    case 'case.policy_rechecked':
      return `${t('Policy', 'السياسة')}: ${d.eligible ? t('eligible', 'مستحق') : t('not eligible', 'مش مستحق')} · ${(d.reason_codes as string[] | undefined)?.join(', ') ?? ''}${
        (d.permitted_remedies as string[] | undefined)?.length
          ? ` · ${t('allows', 'بتسمح بـ')} ${(d.permitted_remedies as string[]).map((r) => label(REMEDIES, r)).join(', ')}`
          : ''
      }`
    case 'case.proposals':
      return `${t('Offered', 'اتعرض على العميل')}: ${((d.proposals as { remedy: string; amount_minor: number; currency: string }[]) ?? [])
        .map((p) => `${label(REMEDIES, p.remedy)}${p.amount_minor ? ` ${money(p.amount_minor, p.currency)}` : ''}`)
        .join(', ')}`
    case 'case.agreement':
      return t('Customer said yes to an offer', 'العميل وافق على عرض')
    case 'agent.plan':
      return `${t('Plan round', 'خطة رقم')} ${d.round}: ${(d.roles as string[]).map(agentName).join(', ')}. ${d.reason ?? ''}`
    case 'agent.finding':
      return String(d.summary ?? t('Finding recorded', 'نتيجة اتسجّلت'))
    case 'agent.reconciled':
      return d.escalate ? `${t('Findings conflict: escalate', 'النتايج متعارضة: تروح لموظف')} (${d.reason})`
        : t('Findings agree, no escalation', 'النتايج متفقة، مش محتاجة موظف')
    case 'agent.role_failed':
      return `${t('Agent failed', 'الـagent فشل')}: ${d.error ?? ''}`
    default:
      if (entry.event_type.startsWith('action.'))
        return `${d.action_type ?? 'action'}: ${d.state ?? entry.event_type} (${t('attempt', 'محاولة')} ${d.attempt_no ?? 1})`
      if (entry.event_type === 'staff.message' || entry.event_type === 'customer.message')
        return `“${d.text}”`
      if (entry.event_type.startsWith('staff.')) return `${label(STAFF_EVENTS, entry.event_type.slice(6))} ${t('by', '·')} ${entry.actor_id}`
      return entry.event_type
  }
}

function actorLabel(entry: TimelineEntry): string {
  if (entry.actor_type === 'agent') return agentName(entry.actor_id)
  if (entry.actor_type === 'customer') return t('Customer', 'العميل')
  if (entry.actor_type === 'staff') return `${t('Staff', 'موظف')} · ${entry.actor_id}`
  return entry.actor_id === 'action-executor' ? t('Departments', 'الأقسام') : t('Workflow', 'النظام')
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
          <span className="tl__what" dir="auto">{describe(entry)}</span>
          <time>{new Date(entry.occurred_at).toLocaleTimeString(locale())}</time>
        </li>
      ))}
    </ol>
  )
}

export function CaseView({ caseId }: { caseId: string }) {
  const [nonce, setNonce] = useState(0)
  const [detail, error] = usePolling(() => caseDetail(caseId), [caseId, nonce])
  if (error && !detail) return <p className="bad">{error}</p>
  if (!detail) return <p className="muted">{t('Loading…', 'بيحمّل…')}</p>
  const working = detail.agents.some((a) => a.status === 'planned')
  return (
    <div className="case-view">
      <header className="case-view__head">
        <div>
          <p className="eyebrow">{t('Case', 'شكوى')} {detail.case_number.slice(0, 18)}</p>
          <h2>
            {detail.order_number ?? t('No order', 'من غير أوردر')} ·{' '}
            {detail.item ? product(detail.item) : label(ISSUES, detail.issue_type)}
          </h2>
          <p className="muted">
            <bdi>{detail.customer ?? t('Customer', 'العميل')}</bdi> · {label(ISSUES, detail.issue_type)}
            {detail.quantity ? ` · ${t('quantity', 'العدد')} ${detail.quantity}` : ''} ·{' '}
            {detail.language === 'ar' ? t('Arabic', 'عربي') : t('English', 'إنجليزي')}
          </p>
        </div>
        <span className={stateClass(detail.state)}>{label(STATES, detail.state)}</span>
      </header>
      <Pipeline state={detail.state} />
      <StaffDesk detail={detail} onDone={() => setNonce((n) => n + 1)} />
      {detail.description && <blockquote dir="auto">{detail.description}</blockquote>}
      <div className="grid2">
        <section className="card">
          <h3>
            {t('Policy decision', 'قرار السياسة')}{' '}
            <small>{t('deterministic code', 'كود ثابت مش AI')}</small>
          </h3>
          {detail.decision ? (
            <>
              <p>
                <span className={detail.decision.eligible ? 'good' : 'bad'}>
                  {detail.decision.eligible ? t('Eligible', 'مستحق') : t('Not eligible', 'مش مستحق')}
                </span>{' '}
                · {detail.decision.reason_codes?.join(', ')}
              </p>
              {detail.offers.length > 0 && (
                <ul className="offers">
                  {detail.offers.map((offer, i) => (
                    <li key={i}>
                      <b>{label(REMEDIES, offer.remedy)}</b>
                      {offer.amount_minor ? ` · ${money(offer.amount_minor, offer.currency)}` : ''}
                      {offer.quantity ? ` · ${t('qty', 'العدد')} ${offer.quantity}` : ''}
                      {offer.destination_masked ? ` · ${offer.destination_masked}` : ''}
                    </li>
                  ))}
                </ul>
              )}
            </>
          ) : (
            <p className="muted">{t('Not decided yet.', 'لسه ما اتقررش.')}</p>
          )}
        </section>
        <section className="card">
          <h3>
            {t('Agent review', 'مراجعة الـagents')} {working && <span className="spinner" aria-label={t('agents working', 'الـagents شغّالين')} />}
          </h3>
          {detail.reconciliation ? (
            <p className={detail.reconciliation.escalate ? 'bad' : 'good'}>
              {detail.reconciliation.escalate
                ? `${t('Escalate', 'تروح لموظف')}: ${detail.reconciliation.reason}`
                : t('Findings reconciled, no conflict', 'النتايج متطابقة ومفيش تعارض')}
            </p>
          ) : (
            <p className="muted">{detail.agents.length ? t('Agents are investigating…', 'الـagents بيحقّقوا…') : t('Not started.', 'لسه ما بدأش.')}</p>
          )}
          <p className="muted small">
            {t(
              'Agents read records only. They cannot move money or change the case.',
              'الـagents بيقروا البيانات بس. ما يقدروش يحرّكوا فلوس أو يغيّروا الشكوى.',
            )}
          </p>
        </section>
      </div>
      {detail.agents.length > 0 && (
        <div className="agents">
          {detail.agents.map((agent) => (
            <AgentCard key={agent.role} agent={agent} />
          ))}
        </div>
      )}
      <section className="card">
        <h3>{t('Live timeline', 'سجل الأحداث المباشر')}</h3>
        <Timeline entries={detail.timeline} />
      </section>
    </div>
  )
}

/** Every case, newest first. Until one is picked, the newest is followed live. */
export function Operations() {
  const [cases, error] = usePolling(listCases, [])
  const [selected, setSelected] = useState<string | null>(null)
  const chosen = selected ?? cases?.[0]?.case_id ?? null
  return (
    <div className="ops">
      <aside className="panel">
        <header className="panel__head">
          <h2>{t('All cases', 'كل الشكاوى')}</h2>
          {selected ? (
            <button className="ghost" onClick={() => setSelected(null)}>
              {t('Follow newest', 'تابع الأحدث')}
            </button>
          ) : (
            <span className="live">● {t('following newest', 'بيتابع الأحدث')}</span>
          )}
        </header>
        {error && <p className="bad">API: {error}</p>}
        <CaseList cases={cases ?? []} selected={chosen} onSelect={setSelected} />
      </aside>
      <section className="panel">
        {chosen ? (
          <CaseView key={chosen} caseId={chosen} />
        ) : (
          <div className="empty">
            <h2>{t('No case yet', 'مفيش شكاوى لسه')}</h2>
            <p className="muted">
              {t(
                'A case appears here as soon as a customer confirms a complaint. Then watch the agents work on it.',
                'الشكوى هتظهر هنا أول ما العميل يأكّدها، وهتشوف الـagents وهما بيشتغلوا عليها.',
              )}
            </p>
          </div>
        )}
      </section>
    </div>
  )
}
