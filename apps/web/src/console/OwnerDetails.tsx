import { useState } from 'react'

import { saveOwnerDetails } from './api'
import { t } from './language'

/** For a new account, and for one made before it was asked. */
export function MobileField({ mobile, onMobile }: { mobile: string; onMobile: (text: string) => void }) {
  return (
    <label>
      {t('Your mobile number', 'رقم موبايلك')}
      <input type="tel" dir="ltr" autoComplete="tel" placeholder="01012345678" value={mobile} onChange={(e) => onMobile(e.target.value)} maxLength={20} required />
    </label>
  )
}

/** What Mostafa asks on a call to know it is really the owner of this account. Never shown back. */
export function OwnerDetails({ saved, onSaved }: { saved: boolean; onSaved: () => void }) {
  const [editing, setEditing] = useState(false)
  const [mobile, setMobile] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await saveOwnerDetails({ mobile })
      onSaved()
      setEditing(false)
      setMobile('')
    } catch {
      setError(t('Check the mobile number', 'راجع رقم الموبايل'))
    }
    setBusy(false)
  }

  return (
    <section className="owner">
      <h2>{t('Your mobile number, to know it is you', 'رقم موبايلك، عشان نتأكد إنه إنت')}</h2>
      <p>
        {saved && !editing
          ? t('Saved. Mostafa asks for its last 4 digits on a call before he opens your order.', 'محفوظ. مصطفى هيسألك عن آخر 4 أرقام منه في المكالمة قبل ما يفتح أوردرك.')
          : t('On a call, Mostafa asks for its last 4 digits, so nobody else can open your orders. We keep only those 4.', 'مصطفى هيسألك عن آخر 4 أرقام منه في المكالمة، عشان محدش غيرك يفتح أوردراتك. وبنحفظ الـ4 أرقام دول بس.')}
      </p>
      {saved && !editing ? (
        <button type="button" onClick={() => setEditing(true)}>
          {t('Change it', 'غيّره')}
        </button>
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault()
            void save()
          }}
        >
          <MobileField mobile={mobile} onMobile={setMobile} />
          <button type="submit" className="primary" disabled={busy || !mobile.trim()}>
            {t('Save', 'احفظ')}
          </button>
          {error && <p role="alert">{error}</p>}
        </form>
      )}
    </section>
  )
}
