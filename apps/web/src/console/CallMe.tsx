import { PhoneIncoming } from 'lucide-react'
import { useEffect, useState } from 'react'

import { loadProfile } from './api'
import { icon } from './icon'
import { t } from './language'

const CHECK_MS = 10_000

const problem = (reason: string) =>
  ({
    bad_number: t('Write an Egyptian mobile number, like 01012345678.', 'اكتب رقم موبايل مصري، زي 01012345678.'),
    too_soon: t('A call was just placed. Wait half a minute.', 'لسه طالبين مكالمة. استنى نص دقيقة.'),
  })[reason] ?? t('The call did not go through. Try again.', 'المكالمة ما خرجتش. جرّب تاني.')

/** Mostafa rings the customer's own mobile. Shown only while the phone line (apps/phone) is open. */
export function CallMe() {
  const [open, setOpen] = useState(false)
  const [number, setNumber] = useState('')
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<{ good: boolean; text: string } | null>(null)

  useEffect(() => {
    let alive = true
    const check = () =>
      void fetch('/phone/status')
        .then(async (response) => response.ok && ((await response.json()) as { ready?: boolean }).ready === true)
        .catch(() => false)
        .then((ready) => alive && setOpen(ready))
    check()
    const timer = setInterval(check, CHECK_MS)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [])

  async function ask() {
    setBusy(true)
    setNote(null)
    try {
      const response = await fetch('/phone/dial', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        // Mostafa then expects the owner of this account, not just anyone who answers.
        body: JSON.stringify({ number, account: loadProfile()?.customer_ref }),
      })
      const body = (await response.json().catch(() => ({}))) as { detail?: string }
      setNote(
        response.ok
          ? { good: true, text: t('Your phone will ring now, from a US number (+1).', 'موبايلك هيرن دلوقتي من رقم أمريكي (\u2066+1\u2069).') }
          : { good: false, text: problem(String(body.detail)) },
      )
    } catch {
      setNote({ good: false, text: problem('') })
    }
    setBusy(false)
  }

  if (!open) return null
  return (
    <form
      className="call-me"
      onSubmit={(event) => {
        event.preventDefault()
        void ask()
      }}
    >
      <label htmlFor="call-me-number">{t('Or Mostafa calls your mobile', 'أو مصطفى يكلمك على موبايلك')}</label>
      <div className="composer">
        <input
          id="call-me-number"
          type="tel"
          autoComplete="tel"
          dir="ltr"
          placeholder="01012345678"
          value={number}
          onChange={(event) => setNumber(event.target.value)}
        />
        <button type="submit" className="primary" disabled={busy || !number.trim()}>
          <PhoneIncoming {...icon} />
          {t('Call me', 'كلّمني')}
        </button>
      </div>
      {note && (
        <p className={note.good ? undefined : 'call-me__bad'} role="status">
          {note.text}
        </p>
      )}
    </form>
  )
}
