import { useState } from 'react'

import { createAccount, signIn, type Profile } from './api'
import { t } from './language'

const LEAST_LETTERS = 6 // the API's shortest password

function trouble(message: string): string {
  if (message.startsWith('Wrong name'))
    return t('The name or the password is wrong.', 'الاسم أو الباسورد غلط.')
  if (message.startsWith('This name already'))
    return t(
      'This name already has an account. Sign in, or pick another name.',
      'الاسم ده ليه حساب. سجّل دخول، أو اختار اسم تاني.',
    )
  return t('That did not work. Try again.', 'ما نفعش. جرّب تاني.')
}

/** Sign in to a store account, or make one. */
export function AccountForm({ onDone }: { onDone: (profile: Profile) => void }) {
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit() {
    if (creating && password.length < LEAST_LETTERS) {
      setError(
        t(
          `The password needs at least ${LEAST_LETTERS} characters.`,
          `الباسورد لازم يكون ${LEAST_LETTERS} حروف أو أرقام على الأقل.`,
        ),
      )
      return
    }
    setBusy(true)
    try {
      onDone(await (creating ? createAccount : signIn)(name.trim(), password))
    } catch (failure) {
      setError(trouble((failure as Error).message))
      setBusy(false)
    }
  }

  const title = creating ? t('Create an account', 'اعمل حساب') : t('Sign in', 'سجّل دخول')
  return (
    <section className="account" aria-label={title}>
      <h1>{title}</h1>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          void submit()
        }}
      >
        <label>
          {t('Name', 'الاسم')}
          <input
            dir="auto"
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
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={creating ? 'new-password' : 'current-password'}
            maxLength={128}
            required
          />
        </label>
        {error && <p role="alert">{error}</p>}
        <button type="submit" disabled={busy || !name.trim() || !password}>
          {creating ? t('Create account', 'اعمل الحساب') : t('Enter', 'دخول')}
        </button>
      </form>
      <button
        type="button"
        className="store__link"
        onClick={() => {
          setCreating((now) => !now)
          setError(null)
        }}
      >
        {creating
          ? t('I already have an account', 'عندي حساب')
          : t('New here? Create an account', 'جديد هنا؟ اعمل حساب')}
      </button>
    </section>
  )
}
