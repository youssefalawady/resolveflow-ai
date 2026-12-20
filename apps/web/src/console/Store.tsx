import { useEffect, useState } from 'react'

import {
  catalog,
  forgetAccount,
  loadAccounts,
  loadCart,
  loadProfile,
  loadScenario,
  myComplaints,
  myOrders,
  newCustomer,
  placeOrder,
  rememberAccount,
  saveCart,
  saveProfile,
  type Cart,
  type MyComplaint,
  type Product,
  type Profile,
  type ShopOrder,
} from './api'
import { Conversation } from './Conversation'

const PICTURES: [RegExp, string][] = [
  [/KETTLE-PRO/, '♨️'],
  [/KETTLE/, '🫖'],
  [/LAMP/, '💡'],
  [/SPEAKER/, '🔊'],
]

const DELIVERY: Record<string, string> = {
  PENDING: 'بنجهّزه',
  IN_TRANSIT: 'في الطريق',
  DELIVERED: 'وصل',
  LOST: 'بندوّر عليه',
}

const ARABIC_NAMES: Record<string, string> = {
  'Electric kettle (pro)': 'غلاية كهربا برو',
  'Electric kettle': 'غلاية كهربا',
  'Desk lamp': 'لمبة مكتب',
  'Bluetooth speaker': 'سماعة بلوتوث',
}
const arabicName = (description: string) => ARABIC_NAMES[description] ?? description

const DELIVERY_FEE_MINOR = 5000
const MOST_OF_ONE = 5 // the API's limit for one product

const price = (minor: number) => `${(minor / 100).toLocaleString('en-US')} جنيه`

function complaintStatus(complaint: MyComplaint): string {
  if (complaint.closed) {
    const last = complaint.messages.filter((m) => m.sender === 'staff').at(-1)
    return last ? `اتقفلت: ${last.text}` : 'اتقفلت'
  }
  if (complaint.state === 'ESCALATED')
    return complaint.with_staff ? 'موظف بيتابعها دلوقتي' : 'مستنية موظف يستلمها'
  if (complaint.state === 'AWAITING_AGREEMENT') return 'مستنيين اختيارك للحل'
  if (complaint.state === 'RESOLVED') return 'اتحلّت'
  return 'بنراجعها'
}

function Stepper({
  name,
  count,
  onChange,
}: {
  name: string
  count: number
  onChange: (count: number) => void
}) {
  return (
    <span className="stepper">
      <button
        type="button"
        aria-label={`زوّد ${name}`}
        disabled={count >= MOST_OF_ONE}
        onClick={() => onChange(count + 1)}
      >
        +
      </button>
      <b>{count}</b>
      <button type="button" aria-label={`قلّل ${name}`} onClick={() => onChange(count - 1)}>
        −
      </button>
    </span>
  )
}

/** The customer's page: products, their orders, and a round button that opens the assistant. */
export function Store() {
  const [profile, setProfile] = useState<Profile | null>(loadProfile)
  const [accounts, setAccounts] = useState<Profile[]>(() => {
    const current = loadProfile()
    return current ? rememberAccount(current) : loadAccounts()
  })
  const [name, setName] = useState('')
  const [products, setProducts] = useState<Product[]>([])
  const [cart, setCart] = useState<Cart>(loadCart)
  const [cartOpen, setCartOpen] = useState(false)
  const [orders, setOrders] = useState<ShopOrder[]>([])
  const [complaints, setComplaints] = useState<MyComplaint[]>([])
  const [note, setNote] = useState<{ good: boolean; text: string } | null>(null)
  const [ordering, setOrdering] = useState(false)
  const [helping, setHelping] = useState(false)

  useEffect(() => {
    void catalog()
      .then(setProducts)
      .catch(() => setNote({ good: false, text: 'المتجر مش متاح دلوقتي. جرّب بعد شوية.' }))
  }, [])

  useEffect(() => {
    if (!profile) return
    let alive = true
    const tick = () => {
      void myOrders()
        .then((list) => alive && setOrders(list))
        .catch((error: Error) => {
          // The shop's data was reset: the saved account no longer exists.
          if (!alive || error.message !== 'Customer not found.') return
          setAccounts(forgetAccount(profile))
          saveProfile(null)
          setProfile(null)
          setNote({ good: false, text: 'الحساب ده ما بقاش موجود. اعمل حساب جديد.' })
        })
      void myComplaints()
        .then((list) => alive && setComplaints(list))
        .catch(() => undefined)
    }
    tick()
    const timer = setInterval(tick, 5000)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [profile])

  function enter(account: Profile) {
    saveProfile(account)
    setAccounts(rememberAccount(account))
    setOrders([])
    setComplaints([])
    setProfile(account)
    setName('')
    setNote(null)
  }

  async function join() {
    // The same name in this browser is the same person coming back, not a new customer.
    const typed = name.trim().toLowerCase()
    const known = accounts.find((account) => account.name.trim().toLowerCase() === typed)
    try {
      enter(known ?? (await newCustomer(name.trim())))
    } catch {
      setNote({ good: false, text: 'ما قدرناش نسجّلك. جرّب تاني.' })
    }
  }

  function leave() {
    saveProfile(null)
    setProfile(null)
    setOrders([])
    setComplaints([])
    setNote(null)
    setHelping(false)
  }

  const picked = products.filter((product) => cart[product.sku] > 0)
  const pieces = picked.reduce((sum, product) => sum + cart[product.sku], 0)
  const goods = picked.reduce((sum, p) => sum + p.unit_price_minor * cart[p.sku], 0)

  function changeCart(next: Cart) {
    setCart(next)
    saveCart(next)
  }

  function setCount(sku: string, count: number) {
    const next = { ...cart, [sku]: count }
    if (count < 1) delete next[sku]
    changeCart(next)
  }

  async function order() {
    if (!profile) {
      setNote({ good: false, text: 'اكتب اسمك فوق الأول عشان نسجّل الأوردر ليك.' })
      return
    }
    setOrdering(true)
    try {
      const items = Object.fromEntries(picked.map((product) => [product.sku, cart[product.sku]]))
      const made = await placeOrder(items, loadScenario())
      setOrders((all) => [made, ...all])
      changeCart({})
      setCartOpen(false)
      setNote({ good: true, text: `طلبك اتسجّل. رقم الأوردر ${made.order_number}` })
    } catch (error) {
      const few = (error as Error).message.includes('quantity of 2')
      setNote({
        good: false,
        text: few ? 'الأوردر لازم يكون فيه قطعتين أو أكتر.' : 'الأوردر ما اتسجّلش. جرّب تاني.',
      })
    }
    setOrdering(false)
  }

  return (
    <div className="store" dir="rtl" lang="ar">
      <header className="store__bar">
        <strong className="store__brand">🛍️ متجر ResolveFlow</strong>
        <button type="button" className="cart-button" aria-expanded={cartOpen} onClick={() => setCartOpen((open) => !open)}>
          🛒 السلة {pieces > 0 && <span>{pieces}</span>}
        </button>
        {profile ? (
          <span className="store__who">
            أهلاً يا {profile.name}
            <button type="button" className="store__link" onClick={leave}>
              خروج
            </button>
          </span>
        ) : (
          <form
            className="store__who"
            onSubmit={(event) => {
              event.preventDefault()
              void join()
            }}
          >
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="اسمك"
              aria-label="اسمك"
              maxLength={60}
            />
            <button type="submit" disabled={!name.trim()}>
              ابدأ
            </button>
          </form>
        )}
      </header>
      <main className="store__main">
        {!profile && accounts.length > 0 && (
          <section className="accounts" aria-label="حساباتك">
            <b>ارجع لحسابك:</b>
            {accounts.map((account) => (
              <button key={account.customer_ref} type="button" onClick={() => enter(account)}>
                👤 {account.name}
              </button>
            ))}
          </section>
        )}
        {note && (
          <p className={note.good ? 'store__note' : 'store__note store__note--bad'} role="status">
            {note.text}
          </p>
        )}
        {cartOpen && (
          <section className="cart" aria-label="السلة">
            <h1>السلة</h1>
            {picked.length === 0 ? (
              <p className="store__empty">السلة فاضية. ضيف اللي يعجبك من المنتجات.</p>
            ) : (
              <>
                <ul>
                  {picked.map((product) => (
                    <li key={product.sku}>
                      <span>{arabicName(product.description)}</span>
                      <Stepper
                        name={`${product.description} في السلة`}
                        count={cart[product.sku]}
                        onChange={(count) => setCount(product.sku, count)}
                      />
                      <b>{price(product.unit_price_minor * cart[product.sku])}</b>
                    </li>
                  ))}
                </ul>
                <p>
                  <span>التوصيل</span> {price(DELIVERY_FEE_MINOR)}
                </p>
                <p className="cart__total">
                  <span>الإجمالي</span> {price(goods + DELIVERY_FEE_MINOR)}
                </p>
                <button type="button" disabled={ordering} onClick={() => void order()}>
                  أكّد الأوردر
                </button>
              </>
            )}
          </section>
        )}
        <h1>منتجاتنا</h1>
        <ul className="store__grid">
          {products.map((product) => {
            const picture = PICTURES.find(([match]) => match.test(product.sku))
            return (
              <li key={product.sku} className="product">
                <span className="product__picture" aria-hidden="true">
                  {picture?.[1] ?? '📦'}
                </span>
                <h2>{arabicName(product.description)}</h2>
                <small>{product.description}</small>
                <b>{price(product.unit_price_minor)}</b>
                <div className="product__buy">
                  {cart[product.sku] > 0 ? (
                    <Stepper
                      name={product.description}
                      count={cart[product.sku]}
                      onChange={(count) => setCount(product.sku, count)}
                    />
                  ) : (
                    <button
                      type="button"
                      aria-label={`ضيف ${product.description}`}
                      onClick={() => setCount(product.sku, 1)}
                    >
                      ضيف للسلة
                    </button>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
        {profile && (
          <>
            <h1>أوردراتي</h1>
            {orders.length === 0 && <p className="store__empty">لسه ما طلبتش حاجة.</p>}
            <ul className="store__orders">
              {orders.map((o) => (
                <li key={o.order_number}>
                  <div>
                    <b dir="ltr">{o.order_number}</b>
                    <span>{o.lines.map((l) => `${arabicName(l.description)} ×${l.quantity}`).join('، ')}</span>
                  </div>
                  <span className="store__tag">{DELIVERY[o.delivery] ?? o.delivery}</span>
                  <b>{price(o.total_minor)}</b>
                  {complaints
                    .filter((c) => c.order_number === o.order_number)
                    .map((c) => (
                      <p key={c.case_id} className="store__complaint">
                        الشكوى: {complaintStatus(c)}
                      </p>
                    ))}
                </li>
              ))}
            </ul>
          </>
        )}
      </main>
      {/* Stays mounted while hidden, so closing the panel does not end a call or lose the chat. */}
      <aside className={helping ? 'help console' : 'help console hidden'} aria-label="المساعدة">
        <div className="help__head">
          <div>
            <b>مصطفى، المساعد الذكي</b>
            <small>اتصل أو اكتب، وأنا أساعدك في أي مشكلة</small>
          </div>
          <button type="button" aria-label="اقفل المساعدة" onClick={() => setHelping(false)}>
            ✕
          </button>
        </div>
        <Conversation key={profile?.customer_ref ?? 'guest'} />
      </aside>
      <button
        type="button"
        className="help-button"
        aria-label="محتاج مساعدة؟"
        aria-expanded={helping}
        onClick={() => setHelping((open) => !open)}
      >
        🎧
      </button>
    </div>
  )
}
