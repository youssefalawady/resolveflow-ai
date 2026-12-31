import { X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { createAccount, signIn, type Profile } from './api'
import { icon } from './icon'
import { MobileField } from './OwnerDetails'
import { t, typed } from './language'

const LEAST_LETTERS = 6 // the API's shortest password

function trouble(message: string): string {
  if (message.startsWith('Wrong name'))
    return t('The name or the password is wrong', 'الاسم أو الباسورد غلط')
  if (message.startsWith('This name already'))
    return t(
      'This name already has an account. Sign in, or pick another name.',
      'الاسم ده ليه حساب. سجّل دخول، أو اختار اسم تاني.',
    )
  if (message.startsWith('Not an Egyptian'))
    return t('Check the mobile number', 'راجع رقم الموبايل')
  return t('That did not work. Try again.', 'ما نفعش. جرّب تاني.')
}

/** A window over the store to sign in to an account, or make one. */
export function AccountForm({
  forOrder,
  onDone,
  onClose,
}: {
  forOrder: boolean // opened by placing an order
  onDone: (profile: Profile) => void
  onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const nameInput = useRef<HTMLInputElement>(null)
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [mobile, setMobile] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    dialog.current?.showModal()
    nameInput.current?.focus()
  }, [])

  async function submit() {
    if (creating && password.length < LEAST_LETTERS) {
      setError(
        t(
          `The password needs at least ${LEAST_LETTERS} characters`,
          `الباسورد لازم يكون ${LEAST_LETTERS} حروف أو أرقام على الأقل`,
        ),
      )
      return
    }
    setBusy(true)
    try {
      onDone(
        await (creating
          ? createAccount(name.trim(), password, { mobile })
          : signIn(name.trim(), password)),
      )
    } catch (failure) {
      setError(trouble((failure as Error).message))
      setBusy(false)
    }
  }

  const title = creating ? t('Create an account', 'اعمل حساب') : t('Sign in', 'سجّل دخول')
  return (
    <dialog
      ref={dialog}
      className="account"
      aria-label={title}
      onClose={onClose}
      onMouseDown={(event) => {
        if (event.target === dialog.current) dialog.current.close() // pressed outside the window
      }}
    >
      <div className="account__body">
        <header className="account__head">
          <h2>{title}</h2>
          <button
            type="button"
            className="quiet"
            aria-label={t('Close the sign-in window', 'اقفل شباك الدخول')}
            onClick={() => dialog.current?.close()}
          >
            <X {...icon} />
          </button>
        </header>
        <p className="account__why" role={forOrder ? 'status' : undefined}>
          {forOrder
            ? t('Sign in first, so the order is yours.', 'سجّل دخول الأول عشان نسجّل الأوردر ليك.')
            : t('Your account keeps your orders and the complaints about them', 'حسابك بيحفظ أوردراتك والشكاوى اللي عليها')}
        </p>
        <form
          onSubmit={(event) => {
            event.preventDefault()
            void submit()
          }}
        >
          <label>
            {t('Name', 'الاسم')}
            <input
              ref={nameInput}
              dir={typed(name)}
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoComplete="username"
              maxLength={60}
              required
            />
          </label>
          <label>
            {t('Password', 'الباسورد')}
            <input
              type="password"
              dir="ltr"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={creating ? 'new-password' : 'current-password'}
              maxLength={128}
              required
            />
          </label>
          {creating && (
            <>
              <MobileField mobile={mobile} onMobile={setMobile} />
              <p className="account__why">
                {t(
                  'On a call, Mostafa asks for its last 4 digits, so nobody else can open your orders.',
                  'في المكالمة مصطفى هيسألك عن آخر 4 أرقام منه، عشان محدش غيرك يفتح أوردراتك.',
                )}
              </p>
            </>
          )}
          {error && <p role="alert">{error}</p>}
          <button type="submit" className="primary" disabled={busy || !name.trim() || !password}>
            {creating ? t('Create account', 'اعمل الحساب') : t('Enter', 'دخول')}
          </button>
        </form>
        <button
          type="button"
          className="link"
          onClick={() => {
            setCreating((now) => !now)
            setError(null)
          }}
        >
          {creating
            ? t('I already have an account', 'عندي حساب')
            : t('New here? Create an account', 'جديد هنا؟ اعمل حساب')}
        </button>
      </div>
    </dialog>
  )
}
