import { useEffect, useState } from 'react'

import {
  inventory,
  loadScenario,
  money,
  saveScenario,
  scenarios,
  staffOrders,
  staffQueue,
  type QueueItem,
} from './api'
import { DELIVERIES, direction, label, language, product, t, times, type Text } from './language'
import { LanguageButton } from './LanguageButton'
import { CaseView, Operations } from './Operations'
import { Mark, OrderTag } from './OrderTag'
import { since, usePolling } from './polling'

type Tab = 'live' | 'queue' | 'inventory' | 'orders' | 'demo'

function Queue({ items, error }: { items: QueueItem[] | null; error: string | null }) {
  // The picked case stays open after it is closed and leaves the list, so its outcome shows.
  const [selected, setSelected] = useState<string | null>(null)
  return (
    <div className="ops">
      <aside className="panel panel--list">
        <header className="panel__head">
          <h2>{t('Needs a person', 'محتاجة موظف')}</h2>
        </header>
        {error && <p className="bad">API: {error}</p>}
        {items?.length === 0 && <p className="muted">{t('Nothing is waiting for a person', 'مفيش حاجة مستنية موظف')}</p>}
        <ul className="case-list">
          {items?.map((item) => (
            <li key={item.case_id}>
              <button
                className={item.case_id === selected ? 'case-row case-row--on' : 'case-row'}
                onClick={() => setSelected(item.case_id)}
              >
                <span className="case-row__top">
                  <strong>{t(item.problem, item.problem_ar)}</strong>
                  {item.priority === 'high' && <span className="state state--warn">{t('Urgent', 'عاجلة')}</span>}
                </span>
                <span className="case-row__who">
                  <bdi>{item.customer}</bdi>{' '}
                  {item.order_number ? <OrderTag number={item.order_number} /> : t('No order', 'من غير أوردر')}
                </span>
                <span className="case-row__sub">
                  {item.claim.claimed_by
                    ? `${t('With', 'مع')} ${item.claim.claimed_by}`
                    : t('Waiting', 'مستنية')}
                  {item.escalated_at ? ` · ${since(item.escalated_at)}` : ''}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </aside>
      <section className="panel">
        {selected ? (
          <CaseView key={selected} caseId={selected} />
        ) : (
          <div className="empty">
            <h2>{t('Pick a problem', 'اختار مشكلة')}</h2>
            <p className="muted">
              {t(
                'You will see what happened, why the assistant stopped, and how to solve it.',
                'هتشوف حصل إيه، والمساعد وقف ليه، وتحلّها إزاي.',
              )}
            </p>
          </div>
        )}
      </section>
    </div>
  )
}

// The columns that hold figures, which line up at their end.
const STOCK_FIGURES = ['Price', 'On hand', 'Reserved', 'Available']
const STOCK_HEADS: Text[] = [
  ['Item', 'المنتج'],
  ['SKU', 'الكود'],
  ['Price', 'السعر'],
  ['On hand', 'الموجود'],
  ['Reserved', 'المحجوز'],
  ['Available', 'المتاح'],
]

function Inventory() {
  const [items, error] = usePolling(inventory, [])
  return (
    <section className="page">
      <h2>{t('Inventory', 'المخزن')}</h2>
      {error && <p className="bad">API: {error}</p>}
      <div className="table-scroll">
        <table className="table">
          <thead>
            <tr>
              {STOCK_HEADS.map((head) => (
                <th key={head[0]} className={STOCK_FIGURES.includes(head[0]) ? 'figure' : undefined}>{t(...head)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {items?.map((item) => (
              <tr key={item.sku}>
                <td>{product(item.description)}</td>
                <td>
                  <code>{item.sku}</code>
                </td>
                <td className="figure">{money(item.unit_price_minor, 'EGP')}</td>
                <td className="figure">{item.on_hand}</td>
                <td className="figure">{item.reserved}</td>
                <td className={item.available > 0 ? 'figure' : 'figure bad'}>
                  {item.available > 0 ? item.available : t('Out of stock', 'خلص')}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

const ORDER_FIGURES = ['Paid', 'Refunded']
const ORDER_HEADS: Text[] = [
  ['Order', 'الأوردر'],
  ['Customer', 'العميل'],
  ['Items', 'المنتجات'],
  ['Delivery', 'التوصيل'],
  ['Paid', 'المدفوع'],
  ['Refunded', 'اللي رجع'],
  ['Replacements', 'البدايل'],
]

function Orders() {
  const [orders, error] = usePolling(staffOrders, [])
  return (
    <section className="page">
      <h2>{t('Orders', 'الأوردرات')}</h2>
      {error && <p className="bad">API: {error}</p>}
      <div className="table-scroll">
        <table className="table">
          <thead>
            <tr>
              {ORDER_HEADS.map((head) => (
                <th key={head[0]} className={ORDER_FIGURES.includes(head[0]) ? 'figure' : undefined}>{t(...head)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {orders?.map((order) => (
              <tr key={order.order_number}>
                <td>
                  <OrderTag number={order.order_number} />
                </td>
                <td>
                  <bdi>{order.customer}</bdi>
                </td>
                <td>
                  {order.lines
                    .map((line) => {
                      const short =
                        order.delivery === 'DELIVERED' && line.delivered_quantity < line.quantity
                      const arrived = `(${line.delivered_quantity} ${t('delivered', 'وصلوا')})`
                      return `${product(line.description)} ${times(line.quantity)}${short ? ` ${arrived}` : ''}`
                    })
                    .join(t(', ', '، '))}
                </td>
                <td>
                  {label(DELIVERIES, order.delivery) || '—'}
                  {order.carrier_damage && <span className="flag">{t('Carrier reported damage', 'شركة الشحن بلّغت عن تلف')}</span>}
                  {order.packing_exception && <span className="flag">{t('Packing exception', 'مشكلة في التغليف')}</span>}
                </td>
                <td className="figure">{money(order.paid_minor, order.currency)}</td>
                <td className={order.refunded_minor ? 'figure good' : 'figure muted'}>
                  {money(order.refunded_minor, order.currency)}
                </td>
                <td>{order.replacements.length ? <code>{order.replacements.join(', ')}</code> : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

const SCENARIOS: Record<string, string> = {
  delivered: 'وصل في ميعاده ومفيش بلاغات',
  damaged: 'وصل، وشركة الشحن بلّغت عن تلف',
  missing_item: 'وصل ناقص قطعة، والمخزن سجّل مشكلة في التغليف',
  late: 'لسه في الطريق، والميعاد عدّى بأيام',
}

const DEMO_NOTES: Record<string, Text> = {
  delivered: [
    'A complaint about damage then has no evidence, so it goes to a person.',
    'ساعتها شكوى التلف مالهاش دليل، فبتروح لموظف.',
  ],
  missing_item: ['The customer has to order two or more.', 'العميل لازم يطلب قطعتين أو أكتر.'],
}

function DemoSettings() {
  const [kinds, setKinds] = useState<Record<string, string>>({})
  const [chosen, setChosen] = useState(loadScenario)
  useEffect(() => {
    void scenarios()
      .then(setKinds)
      .catch(() => undefined)
  }, [])
  return (
    <section className="page">
      <h2>{t('Demo settings', 'إعدادات العرض')}</h2>
      <p className="muted">
        {t(
          'What really happens to the next order placed in the store from this browser. The assistant is not told: the agents have to find it in the records.',
          'اللي هيحصل فعلاً للأوردر الجاي من المتجر على المتصفح ده. المساعد مش بيتقال له: الوكلاء لازم يلاقوه في البيانات.',
        )}
      </p>
      {Object.entries(kinds).map(([kind, text]) => (
        <label key={kind} className="choice">
          <input
            type="radio"
            name="scenario"
            checked={chosen === kind}
            onChange={() => {
              saveScenario(kind)
              setChosen(kind)
            }}
          />
          <span>
            {t(text, SCENARIOS[kind] ?? text)}
            {DEMO_NOTES[kind] && <span className="muted">{t(...DEMO_NOTES[kind])}</span>}
          </span>
        </label>
      ))}
    </section>
  )
}

const TABS: [Tab, Text][] = [
  ['live', ['Cases & agents', 'الشكاوى والوكلاء']],
  ['queue', ['Needs a person', 'محتاجة موظف']],
  ['inventory', ['Inventory', 'المخزن']],
  ['orders', ['Orders', 'الأوردرات']],
  ['demo', ['Demo settings', 'إعدادات العرض']],
]

const HEALTH: Record<string, Text> = {
  online: ['online', 'شغّال'],
  offline: ['offline', 'واقف'],
  checking: ['checking', 'بنتأكد'],
}

/** The company's page: cases and agents live, problems that need a person, stock and orders. */
export function Staff({ health }: { health: string }) {
  const [tab, setTab] = useState<Tab>('live')
  const [queue, queueError] = usePolling(staffQueue, [])
  const waiting = queue?.filter((item) => !item.claim.claimed_by).length ?? 0
  return (
    <div className="console" dir={direction()} lang={language()}>
      <nav className="topbar" aria-label="Main">
        <strong className="brand">
          <Mark />
          ResolveFlow <span>{t('Staff', 'الموظفين')}</span>
        </strong>
        <div className="tabs">
          {TABS.map(([id, name]) => (
            <button
              key={id}
              type="button"
              className={tab === id ? 'tab tab--on' : 'tab'}
              aria-current={tab === id ? 'page' : undefined}
              onClick={() => setTab(id)}
            >
              {t(...name)}
              {id === 'queue' && waiting > 0 && <span className="badge">{waiting}</span>}
            </button>
          ))}
        </div>
        <span className={`health health--${health}`}>API {label(HEALTH, health)}</span>
        <LanguageButton />
      </nav>
      {tab === 'live' && <Operations />}
      {tab === 'queue' && <Queue items={queue} error={queueError} />}
      {tab === 'inventory' && <Inventory />}
      {tab === 'orders' && <Orders />}
      {tab === 'demo' && <DemoSettings />}
    </div>
  )
}
