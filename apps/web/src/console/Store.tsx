import { useEffect, useState } from 'react'

import { AccountForm } from './AccountForm'
import {
  catalog,
  loadCart,
  loadProfile,
  loadScenario,
  myComplaints,
  myOrders,
  placeOrder,
  saveCart,
  saveProfile,
  type Cart,
  type MyComplaint,
  type Product,
  type Profile,
  type ShopOrder,
} from './api'
import { Conversation } from './Conversation'
import { DELIVERIES, direction, label, language, product as productName, t } from './language'
import { LanguageButton } from './LanguageButton'

const PICTURES: [RegExp, string][] = [
  [/KETTLE-PRO/, '♨️'],
  [/KETTLE/, '🫖'],
  [/LAMP/, '💡'],
  [/SPEAKER/, '🔊'],
]

const DELIVERY_FEE_MINOR = 5000
const MOST_OF_ONE = 5 // the API's limit for one product

const price = (minor: number) => `${(minor / 100).toLocaleString('en-US')} ${t('EGP', 'جنيه')}`

function complaintStatus(complaint: MyComplaint): string {
  if (complaint.closed) {
    const last = complaint.messages.filter((m) => m.sender === 'staff').at(-1)
    const closed = t('closed', 'اتقفلت')
    return last ? `${closed}: ${last.text}` : closed
  }
  if (complaint.state === 'ESCALATED')
    return complaint.with_staff
      ? t('a staff member is on it now', 'موظف بيتابعها دلوقتي')
      : t('waiting for a staff member', 'مستنية موظف يستلمها')
  if (complaint.state === 'AWAITING_AGREEMENT') 
    return t('waiting for you to pick a solution', 'مستنيين اختيارك للحل')
  if (complaint.state === 'RESOLVED') return t('solved', 'اتحلّت')
  return t('being reviewed', 'بنراجعها')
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
        aria-label={`${t('One more', 'زوّد')} ${name}`}
        disabled={count >= MOST_OF_ONE}
        onClick={() => onChange(count + 1)}
      >
        +
      </button>
      <b>{count}</b>
      <button type="button" aria-label={`${t('One less', 'قلّل')} ${name}`} onClick={() => onChange(count - 1)}>
        −
      </button>
    </span>
  )
}

/** The customer's page: products, their orders, and a round button that opens the assistant. */
export function Store() {
  const [profile, setProfile] = useState<Profile | null>(loadProfile)
  const [entering, setEntering] = useState(false)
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
      .catch(() => setNote({ good: false, text: t('The store is not available now. Try again soon.', 'المتجر مش متاح دلوقتي. جرّب بعد شوية.') }))
  }, [])

  useEffect(() => {
    if (!profile) return
    let alive = true
    const tick = () => {
      void myOrders()
        .then((list) => alive && setOrders(list))
        .catch((error: Error) => {
          // The shop's data was reset: the saved account no longer exists.
          if (!alive || !['Customer not found.', 'Sign in again.'].includes(error.message)) return
          if (error.message === 'Sign in again.') {
            saveProfile(null)
            setProfile(null)
            setNote({ good: false, text: t('Please sign in again.', 'سجل دخولك مرة أخرى.') })
            return
          }
          saveProfile(null)
          setProfile(null)
          setNote({ good: false, text: t('This account no longer exists. Create a new one.', 'الحساب ده ما بقاش موجود. اعمل حساب جديد.') })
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
    setOrders([])
    setComplaints([])
    setProfile(account)
    setEntering(false)
    setNote(null)
  }

  function leave() {
    void fetch('/api/demo/logout', { method: 'POST' }).catch(() => console.warn('Logout failed'))
    saveProfile(null)
    setProfile(null)
    setOrders([])
    setComplaints([])
    setNote(null)
    setHelping(false)
    changeCart({}) // the next person here starts with their own cart
    setCartOpen(false)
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
      setEntering(true)
      setNote({ good: false, text: t('Sign in first, so the order is yours.', 'سجّل دخول الأول عشان نسجّل الأوردر ليك.') })
      return
    }
    setOrdering(true)
    try {
      const items = Object.fromEntries(picked.map((product) => [product.sku, cart[product.sku]]))
      const made = await placeOrder(items, loadScenario())
      setOrders((all) => [made, ...all])
      changeCart({})
      setCartOpen(false)
      setNote({ good: true, text: `${t('Your order is placed. Order number', 'طلبك اتسجّل. رقم الأوردر')} ${made.order_number}` })
    } catch (error) {
      const few = (error as Error).message.includes('quantity of 2')
      setNote({
        good: false,
        text: few
          ? t('The order needs two pieces or more.', 'الأوردر لازم يكون فيه قطعتين أو أكتر.')
          : t('The order was not placed. Try again.', 'الأوردر ما اتسجّلش. جرّب تاني.'),
      })
    }
    setOrdering(false)
  }

  return (
    <div className="store" dir={direction()} lang={language()}>
      <header className="store__bar">
        <strong className="store__brand">🛍️ {t('ResolveFlow Store', 'متجر ResolveFlow')}</strong>
        <button type="button" className="cart-button" aria-expanded={cartOpen} onClick={() => setCartOpen((open) => !open)}>
          🛒 {t('Cart', 'السلة')} {pieces > 0 && <span>{pieces}</span>}
        </button>
        {profile ? (
          <span className="store__who">
            {t('Hello', 'أهلاً يا')} <bdi>{profile.name}</bdi>
            <button type="button" className="store__link" onClick={leave}>
              {t('Sign out', 'خروج')}
            </button>
          </span>
        ) : (
          <button type="button" aria-expanded={entering} onClick={() => setEntering((open) => !open)}>
            👤 {t('Sign in', 'تسجيل الدخول')}
          </button>
        )}
        <LanguageButton />
      </header>
      <main className="store__main">
        {!profile && entering && <AccountForm onDone={enter} />}
        {note && (
          <p className={note.good ? 'store__note' : 'store__note store__note--bad'} role="status">
            {note.text}
          </p>
        )}
        {cartOpen && (
          <section className="cart" aria-label={t('Cart', 'السلة')}>
            <h1>{t('Cart', 'السلة')}</h1>
            {picked.length === 0 ? (
              <p className="store__empty">
                {t('The cart is empty. Add what you like.', 'السلة فاضية. ضيف اللي يعجبك من المنتجات.')}
              </p>
            ) : (
              <>
                <ul>
                  {picked.map((product) => (
                    <li key={product.sku}>
                      <span>{productName(product.description)}</span>
                      <Stepper
                        name={`${product.description} ${t('in the cart', 'في السلة')}`}
                        count={cart[product.sku]}
                        onChange={(count) => setCount(product.sku, count)}
                      />
                      <b>{price(product.unit_price_minor * cart[product.sku])}</b>
                    </li>
                  ))}
                </ul>
                <p>
                  <span>{t('Delivery', 'التوصيل')}</span> {price(DELIVERY_FEE_MINOR)}
                </p>
                <p className="cart__total">
                  <span>{t('Total', 'الإجمالي')}</span> {price(goods + DELIVERY_FEE_MINOR)}
                </p>
                <button type="button" disabled={ordering} onClick={() => void order()}>
                  {t('Place the order', 'أكّد الأوردر')}
                </button>
              </>
            )}
          </section>
        )}
        <h1>{t('Our products', 'منتجاتنا')}</h1>
        <ul className="store__grid">
          {products.map((product) => {
            const picture = PICTURES.find(([match]) => match.test(product.sku))
            return (
              <li key={product.sku} className="product">
                <span className="product__picture" aria-hidden="true">
                  {picture?.[1] ?? '📦'}
                </span>
                <h2>{productName(product.description)}</h2>
                {language() === 'ar' && <small>{product.description}</small>}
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
                      aria-label={`${t('Add', 'ضيف')} ${product.description}`}
                      onClick={() => setCount(product.sku, 1)}
                    >
                      {t('Add to cart', 'ضيف للسلة')}
                    </button>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
        {profile && (
          <>
            <h1>{t('My orders', 'أوردراتي')}</h1>
            {orders.length === 0 && <p className="store__empty">{t('You have not ordered anything yet.', 'لسه ما طلبتش حاجة.')}</p>}
            <ul className="store__orders">
              {orders.map((o) => (
                <li key={o.order_number}>
                  <div>
                    <b dir="ltr">{o.order_number}</b>
                    <span>{o.lines.map((l) => `${productName(l.description)} ×${l.quantity}`).join(t(', ', '، '))}</span>
                  </div>
                  <span className="store__tag">{label(DELIVERIES, o.delivery)}</span>
                  <b>{price(o.total_minor)}</b>
                  {complaints
                    .filter((c) => c.order_number === o.order_number)
                    .map((c) => (
                      <p key={c.case_id} className="store__complaint">
                        {t('Complaint', 'الشكوى')}: {complaintStatus(c)}
                      </p>
                    ))}
                </li>
              ))}
            </ul>
          </>
        )}
      </main>
      {/* Stays mounted while hidden, so closing the panel does not end a call or lose the chat. */}
      <aside className={helping ? 'help console' : 'help console hidden'} aria-label={t('Help', 'المساعدة')}>
        <div className="help__head">
          <div>
            <b>{t('Mostafa, the AI assistant', 'مصطفى، المساعد الذكي')}</b>
            <small>{t('Call or write, and I will help with any problem', 'اتصل أو اكتب، وأنا أساعدك في أي مشكلة')}</small>
          </div>
          <button type="button" aria-label={t('Close help', 'اقفل المساعدة')} onClick={() => setHelping(false)}>
            ✕
          </button>
        </div>
        <Conversation key={profile?.customer_ref ?? 'guest'} />
      </aside>
      <button
        type="button"
        className="help-button"
        aria-label={t('Need help?', 'محتاج مساعدة؟')}
        aria-expanded={helping}
        onClick={() => setHelping((open) => !open)}
      >
        🎧
      </button>
    </div>
  )
}
