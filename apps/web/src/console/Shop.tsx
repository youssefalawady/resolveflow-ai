import { useEffect, useState } from 'react'

import {
  catalog,
  loadProfile,
  money,
  myOrders,
  newCustomer,
  placeOrder,
  saveProfile,
  scenarios,
  type Product,
  type Profile,
  type ShopOrder,
} from './api'

const SCENARIO_AR: Record<string, string> = {
  delivered: 'وصل سليم',
  damaged: 'وصل بايظ (شركة الشحن بلّغت)',
  missing_item: 'وصل ناقص قطعة',
  late: 'متأخر ولسه في الطريق',
}

/** Who is testing, their orders, and a form to place a fictional order to complain about. */
export function Shop({ onProfile }: { onProfile: (profile: Profile | null) => void }) {
  const [profile, setProfile] = useState<Profile | null>(loadProfile)
  const [name, setName] = useState('')
  const [orders, setOrders] = useState<ShopOrder[]>([])
  const [products, setProducts] = useState<Product[]>([])
  const [kinds, setKinds] = useState<string[]>([])
  const [sku, setSku] = useState('')
  const [quantity, setQuantity] = useState(1)
  const [scenario, setScenario] = useState('damaged')
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    void catalog()
      .then((items) => {
        setProducts(items)
        setSku((current) => current || items[0]?.sku || '')
      })
      .catch(() => undefined)
    void scenarios()
      .then((all) => setKinds(Object.keys(all)))
      .catch(() => undefined)
  }, [])

  useEffect(() => {
    if (!profile) return
    let alive = true
    void myOrders()
      .then((list) => alive && setOrders(list))
      .catch((e: Error) => alive && setError(e.message))
    return () => {
      alive = false
    }
  }, [profile])

  async function join() {
    try {
      const made = await newCustomer(name.trim())
      saveProfile(made)
      setProfile(made)
      onProfile(made)
      setError(null)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  async function order() {
    try {
      const made = await placeOrder(sku, quantity, scenario)
      setOrders((all) => [made, ...all])
      setError(null)
      setOpen(false)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  function leave() {
    saveProfile(null)
    setProfile(null)
    setOrders([])
    onProfile(null)
  }

  if (!profile) {
    return (
      <div className="shop">
        <p className="muted small">
          اعمل عميل خاص بيك عشان تعمل أوردرات وتشتكي عليها. كل واحد بيشوف أوردراته بس.
        </p>
        <form
          className="row"
          onSubmit={(event) => {
            event.preventDefault()
            void join()
          }}
        >
          <input
            dir="auto"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="اسمك"
            aria-label="Your name"
          />
          <button type="submit" disabled={!name.trim()}>
            ابدأ
          </button>
        </form>
        <p className="muted small">أو جرّب بالعميل التجريبي المشترك (3 أوردرات جاهزة).</p>
        {error && <p className="bad">{error}</p>}
      </div>
    )
  }

  return (
    <div className="shop">
      <div className="shop__who">
        <span>
          👤 <b>{profile.name}</b> <small className="muted">{profile.customer_ref}</small>
        </span>
        <span className="row">
          <button type="button" onClick={() => setOpen((v) => !v)}>
            + أوردر جديد
          </button>
          <button type="button" className="ghost" onClick={leave}>
            خروج
          </button>
        </span>
      </div>
      {open && (
        <form
          className="shop__form"
          onSubmit={(event) => {
            event.preventDefault()
            void order()
          }}
        >
          <label>
            المنتج
            <select value={sku} onChange={(e) => setSku(e.target.value)} aria-label="Product">
              {products.map((p) => (
                <option key={p.sku} value={p.sku}>
                  {p.description} · {money(p.unit_price_minor, 'EGP')}
                </option>
              ))}
            </select>
          </label>
          <label>
            العدد
            <input
              type="number"
              min={1}
              max={5}
              value={quantity}
              onChange={(e) => setQuantity(Number(e.target.value))}
              aria-label="Quantity"
            />
          </label>
          <label>
            حصل إيه للأوردر
            <select value={scenario} onChange={(e) => setScenario(e.target.value)} aria-label="Scenario">
              {kinds.map((kind) => (
                <option key={kind} value={kind}>
                  {SCENARIO_AR[kind] ?? kind}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" disabled={!sku}>
            اطلب
          </button>
        </form>
      )}
      {orders.length === 0 ? (
        <p className="muted small">مفيش أوردرات لسه. اعمل أوردر واشتكي عليه.</p>
      ) : (
        <table>
          <tbody>
            {orders.map((o) => (
              <tr key={o.order_number}>
                <td>
                  <b>{o.order_number}</b>
                </td>
                <td>
                  {o.lines
                    .map((l) => `${l.description} ×${l.quantity}${l.delivered_quantity < l.quantity && o.delivery === 'DELIVERED' ? ` (وصل ${l.delivered_quantity})` : ''}`)
                    .join(', ')}
                </td>
                <td>{o.delivery}</td>
                <td>{money(o.total_minor, o.currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {error && <p className="bad">{error}</p>}
    </div>
  )
}
