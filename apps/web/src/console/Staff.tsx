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
import { CaseView, Operations } from './Operations'
import { since, usePolling } from './polling'

type Tab = 'live' | 'queue' | 'inventory' | 'orders' | 'demo'

function Queue({ items, error }: { items: QueueItem[] | null; error: string | null }) {
  // The picked case stays open after it is closed and leaves the list, so its outcome shows.
  const [selected, setSelected] = useState<string | null>(null)
  return (
    <div className="ops">
      <aside className="panel">
        <header className="panel__head">
          <h2>Needs a person</h2>
        </header>
        {error && <p className="bad">API: {error}</p>}
        {items?.length === 0 && <p className="muted">Nothing is waiting for a person.</p>}
        <ul className="case-list">
          {items?.map((item) => (
            <li key={item.case_id}>
              <button
                className={item.case_id === selected ? 'case-row case-row--on' : 'case-row'}
                onClick={() => setSelected(item.case_id)}
              >
                <span className="case-row__top">
                  <strong>{item.problem}</strong>
                  {item.priority === 'high' && <span className="state state--warn">high</span>}
                </span>
                <span>
                  <bdi>{item.customer}</bdi> · {item.order_number ?? 'no order'}
                </span>
                <span className="case-row__sub">
                  {item.claim.claimed_by ? `with ${item.claim.claimed_by}` : 'waiting'}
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
            <h2>Pick a problem</h2>
            <p className="muted">
              You will see what happened, why the assistant stopped, and how to solve it.
            </p>
          </div>
        )}
      </section>
    </div>
  )
}

function Inventory() {
  const [items, error] = usePolling(inventory, [])
  return (
    <section className="panel page">
      <h2>Inventory</h2>
      {error && <p className="bad">API: {error}</p>}
      <table className="table">
        <thead>
          <tr>
            {['Item', 'SKU', 'Price', 'On hand', 'Reserved', 'Available'].map((head) => (
              <th key={head}>{head}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items?.map((item) => (
            <tr key={item.sku}>
              <td>{item.description}</td>
              <td>{item.sku}</td>
              <td>{money(item.unit_price_minor, 'EGP')}</td>
              <td>{item.on_hand}</td>
              <td>{item.reserved}</td>
              <td className={item.available > 0 ? 'good' : 'bad'}>
                {item.available > 0 ? item.available : 'Out of stock'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function Orders() {
  const [orders, error] = usePolling(staffOrders, [])
  return (
    <section className="panel page">
      <h2>Orders</h2>
      {error && <p className="bad">API: {error}</p>}
      <table className="table">
        <thead>
          <tr>
            {['Order', 'Customer', 'Items', 'Delivery', 'Paid', 'Refunded', 'Replacements'].map(
              (head) => (
                <th key={head}>{head}</th>
              ),
            )}
          </tr>
        </thead>
        <tbody>
          {orders?.map((order) => (
            <tr key={order.order_number}>
              <td>{order.order_number}</td>
              <td>
                <bdi>{order.customer}</bdi>
              </td>
              <td>
                {order.lines
                  .map((line) => {
                    const short =
                      order.delivery === 'DELIVERED' && line.delivered_quantity < line.quantity
                    return `${line.description} ×${line.quantity}${short ? ` (${line.delivered_quantity} delivered)` : ''}`
                  })
                  .join(', ')}
              </td>
              <td>
                {order.delivery ?? '—'}
                {order.carrier_damage && <span className="bad"> · carrier reported damage</span>}
                {order.packing_exception && <span className="bad"> · packing exception</span>}
              </td>
              <td>{money(order.paid_minor, order.currency)}</td>
              <td className={order.refunded_minor ? 'good' : 'muted'}>
                {money(order.refunded_minor, order.currency)}
              </td>
              <td>{order.replacements.join(', ') || '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

const DEMO_NOTES: Record<string, string> = {
  delivered: 'A complaint about damage then has no evidence, so it goes to a person.',
  missing_item: 'The customer has to order two or more.',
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
    <section className="panel page">
      <h2>Demo settings</h2>
      <p className="muted">
        What really happens to the next order placed in the store from this browser. The assistant
        is not told: the agents have to find it in the records.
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
            {text}. <span className="muted">{DEMO_NOTES[kind]}</span>
          </span>
        </label>
      ))}
    </section>
  )
}

const TABS: [Tab, string][] = [
  ['live', 'Cases & agents'],
  ['queue', 'Needs a person'],
  ['inventory', 'Inventory'],
  ['orders', 'Orders'],
  ['demo', 'Demo settings'],
]

/** The company's page: cases and agents live, problems that need a person, stock and orders. */
export function Staff({ health }: { health: string }) {
  const [tab, setTab] = useState<Tab>('live')
  const [queue, queueError] = usePolling(staffQueue, [])
  const waiting = queue?.filter((item) => !item.claim.claimed_by).length ?? 0
  return (
    <div className="console">
      <nav className="topbar" aria-label="Main">
        <strong className="brand">
          ResolveFlow <span>Staff</span>
        </strong>
        {TABS.map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={tab === id ? 'tab tab--on' : 'tab'}
            aria-current={tab === id ? 'page' : undefined}
            onClick={() => setTab(id)}
          >
            {label}
            {id === 'queue' && waiting > 0 && <span className="badge">{waiting}</span>}
          </button>
        ))}
        <span className={`health health--${health}`}>API {health}</span>
      </nav>
      {tab === 'live' && <Operations />}
      {tab === 'queue' && <Queue items={queue} error={queueError} />}
      {tab === 'inventory' && <Inventory />}
      {tab === 'orders' && <Orders />}
      {tab === 'demo' && <DemoSettings />}
    </div>
  )
}
