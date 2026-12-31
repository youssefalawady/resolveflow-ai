import {
  Bot,
  Check,
  Compass,
  CreditCard,
  Package,
  Scale,
  ScrollText,
  UserRound,
  Warehouse,
  X,
  type LucideIcon,
} from 'lucide-react'
import { useState } from 'react'

import {
  caseDetail,
  listCases,
  money,
  type AgentStatus,
  type CaseRow,
  type TimelineEntry,
} from './api'
import { icon } from './icon'
import { ISSUES, label, locale, product, REMEDIES, STATES, t, type Text } from './language'
import { OrderTag } from './OrderTag'
import { since, usePolling } from './polling'
import { StaffDesk } from './StaffDesk'

const PATH = ['INTAKE', 'INVESTIGATE', 'RECONCILE', 'PROPOSE', 'AWAITING_AGREEMENT', 'EXECUTE', 'RESOLVED']

const AGENTS: Record<string, { name: Text; job: Text; icon: LucideIcon }> = {
  coordinator: { name: ['Coordinator', 'المنسّق'], job: ['Plans which agents investigate', 'بيحدد مين من الوكلاء يحقّق'], icon: Compass },
  order_investigator: { name: ['Order investigator', 'محقق الأوردرات'], job: ['Order and delivery records', 'بيانات الأوردر والتوصيل'], icon: Package },
  warehouse: { name: ['Warehouse', 'المخزن'], job: ['Stock for a replacement', 'هل فيه بديل متاح'], icon: Warehouse },
  finance: { name: ['Finance', 'المالية'], job: ['Payments and refunds', 'المدفوعات والاسترجاع'], icon: CreditCard },
  policy_checker: { name: ['Policy checker', 'مراجع السياسة'], job: ['Re-reads the policy decision', 'بيراجع قرار السياسة'], icon: ScrollText },
  escalation: { name: ['Escalation', 'التصعيد'], job: ['Hand-off note for staff', 'بيكتب ملخص للموظف'], icon: UserRound },
  reconciler: { name: ['Reconciler', 'المطابق'], job: ['Compares all findings', 'بيقارن كل النتايج'], icon: Scale },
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
  if (!cases.length) return <p className="muted">{t('No cases yet', 'مفيش شكاوى لسه')}</p>
  return (
    <ul className="case-list">
      {cases.map((row) => (
        <li key={row.case_id}>
          <button
            className={row.case_id === selected ? 'case-row case-row--on' : 'case-row'}
            onClick={() => onSelect(row.case_id)}
          >
            <span className="case-row__top">
              <OrderTag number={row.order_number ?? row.case_number.slice(0, 12)} />
              <span className={stateClass(row.state)}>{label(STATES, row.state)}</span>
            </span>
            <span className="case-row__sub">
              {label(ISSUES, row.issue_type) || t('Not confirmed', 'لسه ما اتأكدتش')} · <bdi>{row.customer ?? t('Customer', 'عميل')}</bdi>
            </span>
            <span className="case-row__sub case-row__foot">
              <span>{since(row.created_at)}</span>
              {row.agents_planned > 0 && (
                <span>
                  {t('agents', 'الوكلاء')} {row.agents_done}/{row.agents_planned}
                </span>
              )}
            </span>
            {row.agents_done < row.agents_planned && (
              <span className="meter" aria-hidden="true">
                <span style={{ transform: `scaleX(${row.agents_done / row.agents_planned})` }} />
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  )
}

/** The step the case had reached when it went to a person, from its own history. */
function stoppedAt(timeline: TimelineEntry[]): number {
  const handOver = timeline.filter((e) => e.event_type === 'case.transitioned' && e.detail.to === 'ESCALATED').at(-1)
  return PATH.indexOf(String(handOver?.detail.from))
}

/** The case's route through the steps; it branches off to a person where the automation stopped. */
function Pipeline({ state, timeline }: { state: string; timeline: TimelineEntry[] }) {
  const escalated = state === 'ESCALATED'
  const at = escalated ? stoppedAt(timeline) : PATH.indexOf(state)
  const step = (index: number) => {
    if (escalated && index === at) return 'pipe pipe--stopped'
    if (index < at || state === 'RESOLVED') return 'pipe pipe--done'
    return index === at ? 'pipe pipe--now' : 'pipe'
  }
  const branch = <span className="pipe__branch">{t('Passed to staff', 'اتحوّلت لموظف')}</span>
  return (
    <ol className={escalated ? 'pipeline pipeline--branched' : 'pipeline'}>
      {PATH.map((name, index) => (
        <li key={name} className={step(index)} aria-current={index === at ? 'step' : undefined}>
          {label(STATES, name)}
          {escalated && index === Math.max(at, 0) && branch}
        </li>
      ))}
    </ol>
  )
}

function AgentCard({ agent }: { agent: AgentStatus }) {
  const info = AGENTS[agent.role] ?? { name: [agent.role, agent.role], job: ['', ''], icon: Bot }
  const Icon = info.icon
  return (
    <article className={`agent agent--${agent.status}`}>
      <header>
        <Icon {...icon} />
        <div>
          <strong>{t(...info.name)}</strong>
          <small>{t(...info.job)}</small>
        </div>
      </header>
      <div className="agent__found">
        {agent.summary && <p dir="auto">{agent.summary}</p>}
        {agent.failure && <p className="bad">{agent.failure}</p>}
        {agent.recommended_remedy && (
          <p className="hint">
            {t('Suggests', 'بيقترح')}: <b>{label(REMEDIES, agent.recommended_remedy)}</b>{' '}
            ({t('advisory, policy decides', 'مجرد رأي، السياسة هي اللي بتقرر')})
          </p>
        )}
        {agent.missing_evidence.length > 0 && (
          <p className="hint">{t('Missing', 'ناقص')}: {agent.missing_evidence.join('; ')}</p>
        )}
        {agent.conflicts.length > 0 && <p className="bad">{t('Conflicts', 'تعارض')}: {agent.conflicts.join('; ')}</p>}
      </div>
      <span className="agent__status">
        {agent.status === 'planned' ? (
          <>
            <span className="spinner" aria-hidden="true" /> {t('Working', 'شغّال')}
          </>
        ) : agent.status === 'done' ? (
          <>
            <Check {...icon} size={16} /> {t('Done', 'خلص')}
          </>
        ) : (
          <>
            <X {...icon} size={16} /> {t('Failed', 'فشل')}
          </>
        )}
      </span>
    </article>
  )
}

const STAFF_EVENTS: Record<string, Text> = {
  claimed: ['Taken', 'استلمها'],
  released: ['Given back', 'رجّعها'],
  closed: ['Closed', 'قفلها'],
}

const agentName = (role: string) => (AGENTS[role] ? t(...AGENTS[role].name) : role)

function describe(entry: TimelineEntry): string {
  const d = entry.detail as Record<string, unknown>
  switch (entry.event_type) {
    case 'complaint.submitted':
      return t('Customer confirmed the complaint', 'العميل أكّد الشكوى')
    case 'case.transitioned':
      return `${label(STATES, String(d.from))} ${t('→', '←')} ${label(STATES, String(d.to))}${d.reason ? ` (${d.reason})` : ''}`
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
      return `${t('Agent failed', 'الوكيل فشل')}: ${d.error ?? ''}`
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
          <time>{new Date(entry.occurred_at).toLocaleTimeString(locale(), { timeStyle: 'short' })}</time>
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
          <p className="case-number" dir="ltr">
            {detail.case_number.slice(0, 18)}
          </p>
          <h2>
            {detail.item ? product(detail.item) : label(ISSUES, detail.issue_type)}
            {detail.order_number ? <OrderTag number={detail.order_number} /> : t('No order', 'من غير أوردر')}
          </h2>
          <p className="muted">
            <bdi>{detail.customer ?? t('Customer', 'العميل')}</bdi> · {label(ISSUES, detail.issue_type)}
            {detail.quantity ? ` · ${t('quantity', 'العدد')} ${detail.quantity}` : ''} ·{' '}
            {detail.language === 'ar' ? t('Arabic', 'عربي') : t('English', 'إنجليزي')}
          </p>
        </div>
        <span className={stateClass(detail.state)}>{label(STATES, detail.state)}</span>
      </header>
      <Pipeline state={detail.state} timeline={detail.timeline} />
      <StaffDesk detail={detail} onDone={() => setNonce((n) => n + 1)} />
      {detail.description && <blockquote dir="auto">{detail.description}</blockquote>}
      <div className="grid2">
        <section className="card">
          <h3>
            {t('Policy decision', 'قرار السياسة')}{' '}
            <small>{t('fixed rules, not AI', 'قواعد ثابتة مش AI')}</small>
          </h3>
          {detail.decision ? (
            <>
              <p>
                <span className={detail.decision.eligible ? 'good' : 'bad'}>
                  {detail.decision.eligible ? t('Eligible', 'مستحق') : t('Not eligible', 'مش مستحق')}
                </span>{' '}
                <code>{detail.decision.reason_codes?.join(', ')}</code>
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
            <p className="muted">{t('Not decided yet', 'لسه ما اتقررش')}</p>
          )}
        </section>
        <section className="card">
          <h3>
            {t('Agent review', 'مراجعة الوكلاء')} {working && <span className="spinner" aria-label={t('agents working', 'الوكلاء شغّالين')} />}
          </h3>
          {detail.reconciliation ? (
            <p className={detail.reconciliation.escalate ? 'bad' : 'good'}>
              {detail.reconciliation.escalate
                ? `${t('Escalate', 'تروح لموظف')}: ${detail.reconciliation.reason}`
                : t('Findings reconciled, no conflict', 'النتايج متطابقة ومفيش تعارض')}
            </p>
          ) : (
            <p className="muted">{detail.agents.length ? t('Agents are investigating…', 'الوكلاء بيحقّقوا…') : t('Not started', 'لسه ما بدأش')}</p>
          )}
          <p className="muted small">
            {t(
              'Agents read records only. They cannot move money or change the case.',
              'الوكلاء بيقروا البيانات بس. ما يقدروش يحرّكوا فلوس أو يغيّروا الشكوى.',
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
      <aside className="panel panel--list">
        <header className="panel__head">
          <h2>{t('All cases', 'كل الشكاوى')}</h2>
          {selected ? (
            <button className="quiet" onClick={() => setSelected(null)}>
              {t('Follow newest', 'تابع الأحدث')}
            </button>
          ) : (
            <span className="live">{t('Following newest', 'بيتابع الأحدث')}</span>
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
                'الشكوى هتظهر هنا أول ما العميل يأكّدها، وهتشوف الوكلاء وهما بيشتغلوا عليها.',
              )}
            </p>
          </div>
        )}
      </section>
    </div>
  )
}
