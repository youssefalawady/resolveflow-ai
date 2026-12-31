import { Headphones, Minus, Plus, ShoppingCart, UserRound, X } from 'lucide-react'
import { useEffect, useState } from 'react'

import { AccountForm } from './AccountForm'
import { OwnerDetails } from './OwnerDetails'
import {
  catalog,
  loadCart,
  loadProfile,
  loadScenario,
  myComplaints,
  myOrders,
  ownerDetailsSaved,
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
import { icon } from './icon'
import { DELIVERIES, direction, label, language, product as productName, t, times } from './language'
import { LanguageButton } from './LanguageButton'
import { Mark, OrderTag } from './OrderTag'
import { ProductPicture } from './ProductPicture'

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
      <button type="button" aria-label={`${t('One less', 'قلّل')} ${name}`} onClick={() => onChange(count - 1)}>
        <Minus {...icon} />
      </button>
      <b>{count}</b>
      <button
        type="button"
        aria-label={`${t('One more', 'زوّد')} ${name}`}
        disabled={count >= MOST_OF_ONE}
        onClick={() => onChange(count + 1)}
      >
        <Plus {...icon} />
      </button>
    </span>
  )
}

/** The customer's page: products, their orders, and a round button that opens the assistant. */
export function Store() {
  const [profile, setProfile] = useState<Profile | null>(loadProfile)
  const [ownerSaved, setOwnerSaved] = useState<boolean | null>(null)
  const [entering, setEntering] = useState<false | 'account' | 'order'>(false)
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
    void ownerDetailsSaved()
      .then((saved) => alive && setOwnerSaved(saved))
      .catch(() => undefined)
    return () => {
      alive = false
      setOwnerSaved(null)
    }
  }, [profile])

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
      setEntering('order')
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
        <strong className="store__brand">
          <Mark />
          {t('ResolveFlow Store', 'متجر ResolveFlow')}
        </strong>
        <button type="button" className="quiet cart-button" aria-expanded={cartOpen} onClick={() => setCartOpen((open) => !open)}>
          <ShoppingCart {...icon} />
          {t('Cart', 'السلة')} {pieces > 0 && <span>{pieces}</span>}
        </button>
        {profile ? (
          <span className="store__who">
            <UserRound {...icon} />
            <bdi>{profile.name}</bdi>
            <button type="button" className="link" onClick={leave}>
              {t('Sign out', 'خروج')}
            </button>
          </span>
        ) : (
          <button type="button" className="quiet" aria-haspopup="dialog" onClick={() => setEntering('account')}>
            <UserRound {...icon} />
            {t('Sign in', 'تسجيل الدخول')}
          </button>
        )}
        <LanguageButton />
      </header>
      <main className="store__main">
        {note && (
          <p className={note.good ? 'store__note' : 'store__note store__note--bad'} role="status">
            {note.text}
          </p>
        )}
        {profile && ownerSaved === false && (
          <OwnerDetails key={profile.customer_ref} saved={false} onSaved={() => setOwnerSaved(true)} />
        )}
        {cartOpen && (
          <section className="cart" aria-label={t('Cart', 'السلة')}>
            <h2>{t('Cart', 'السلة')}</h2>
            {picked.length === 0 ? (
              <p className="store__empty">
                {t('The cart is empty. Add what you like.', 'السلة فاضية. ضيف اللي يعجبك من المنتجات.')}
              </p>
            ) : (
              <div className="cart__body">
                <ul>
                  {picked.map((product) => (
                    <li key={product.sku}>
                      <ProductPicture sku={product.sku} alone />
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
                <div className="cart__sum">
                  <p>
                    <span>{t('Delivery', 'التوصيل')}</span> {price(DELIVERY_FEE_MINOR)}
                  </p>
                  <p className="cart__total">
                    <span>{t('Total', 'الإجمالي')}</span> {price(goods + DELIVERY_FEE_MINOR)}
                  </p>
                  <button type="button" className="primary" disabled={ordering} onClick={() => void order()}>
                    {t('Place the order', 'أكّد الأوردر')}
                  </button>
                </div>
              </div>
            )}
          </section>
        )}
        <section className="shop">
          <h1>
            {t(
              'Small appliances for your home, and Mostafa to call if one arrives broken',
              'أجهزة صغيرة لبيتك، ولو حاجة وصلت بايظة كلّم مصطفى',
            )}
          </h1>
          <p>
            {t(
              'Mostafa is our AI assistant. It looks up your order, checks what happened, then offers a solution or passes you to a person.',
              'مصطفى هو المساعد الذكي بتاعنا. بيراجع الأوردر ويشوف حصل إيه، وبعدها يعرض عليك حل أو يحوّلك لموظف.',
            )}
          </p>
          <ul className="shelf" aria-label={t('Our products', 'منتجاتنا')}>
            {products.map((product) => (
              <li key={product.sku} className="product">
                <ProductPicture sku={product.sku} />
                <b className="price-label">{price(product.unit_price_minor)}</b>
                <h2>{productName(product.description)}</h2>
                {language() === 'ar' && <small>{product.description}</small>}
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
            ))}
          </ul>
        </section>
        {profile && (
          <>
            {ownerSaved && <OwnerDetails key={profile.customer_ref} saved onSaved={() => undefined} />}
            <h2>{t('My orders', 'أوردراتي')}</h2>
            {orders.length === 0 && <p className="store__empty">{t('No orders yet', 'لسه مفيش أوردرات')}</p>}
            <ul className="store__orders">
              {orders.map((o) => (
                <li key={o.order_number}>
                  <div>
                    <OrderTag number={o.order_number} />
                    <span>{o.lines.map((l) => `${productName(l.description)} ${times(l.quantity)}`).join(t(', ', '، '))}</span>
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
      {!profile && entering && (
        <AccountForm forOrder={entering === 'order'} onDone={enter} onClose={() => setEntering(false)} />
      )}
      {/* Stays mounted while hidden, so closing the panel does not end a call or lose the chat. */}
      <aside className={helping ? 'help' : 'help hidden'} aria-label={t('Help', 'المساعدة')}>
        <div className="help__head">
          <div>
            <b>{t('Mostafa, the AI assistant', 'مصطفى، المساعد الذكي')}</b>
            <small>{t('Call or write about a problem with an order', 'اتصل أو اكتب عن أي مشكلة في أوردر')}</small>
          </div>
          <button type="button" className="quiet" aria-label={t('Close help', 'اقفل المساعدة')} onClick={() => setHelping(false)}>
            <X {...icon} />
          </button>
        </div>
        <Conversation key={profile?.customer_ref ?? 'guest'} />
      </aside>
      {!helping && (
        <button
          type="button"
          className="primary help-button"
          aria-label={t('Need help?', 'محتاج مساعدة؟')}
          onClick={() => setHelping(true)}
        >
          <Headphones {...icon} />
          <span>{t('Need help?', 'محتاج مساعدة؟')}</span>
        </button>
      )}
    </div>
  )
}
