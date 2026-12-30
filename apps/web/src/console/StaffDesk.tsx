import { useState } from 'react'

import { staffAction, STAFF_ID, type CaseDetail } from './api'
import { label, language, t, type Text } from './language'

const OUTCOMES: Record<string, Text> = {
  resolved_by_staff: ['Solved by staff', 'الموظف حلّها'],
  customer_contacted: ['Customer contacted', 'تم التواصل مع العميل'],
  no_action_needed: ['No action needed', 'مش محتاجة إجراء'],
}

/** A problem the assistant could not settle: what it is, how to solve it, and the customer. */
export function StaffDesk({ detail, onDone }: { detail: CaseDetail; onDone: () => void }) {
  const [note, setNote] = useState('')
  const [message, setMessage] = useState('')
  const [answer, setAnswer] = useState('')
  const [outcome, setOutcome] = useState('resolved_by_staff')
  const [error, setError] = useState<string | null>(null)
  if (detail.state !== 'ESCALATED') return null

  const { claim, guide, messages = [] } = detail
  const run = (
    action: 'claim' | 'release' | 'close' | 'message',
    body: Record<string, unknown> = {},
    clear?: () => void,
  ) =>
    staffAction(detail.case_id, action, body)
      .then(() => {
        setError(null)
        clear?.()
        onDone()
      })
      .catch((e: Error) => setError(e.message))

  return (
    <section className="card desk" aria-label={t('Staff desk', 'مكتب الموظف')}>
      <h3>
        🙋 {t('Needs a person', 'محتاجة موظف')} <small>{detail.reason}</small>
      </h3>
      {guide && (
        <>
          <p>
            <b>{t(guide.problem, guide.problem_ar)}</b>
          </p>
          <p className="eyebrow">{t('How to solve it', 'تحلّها إزاي')}</p>
          <ol className="steps">
            {(language() === 'ar' ? guide.steps_ar : guide.steps).map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
        </>
      )}
      {detail.handoff_note && <p className="handoff" dir="auto">{detail.handoff_note}</p>}
      {messages.length > 0 && (
        <div className="desk__chat" aria-label={t('Messages with the customer', 'الرسايل مع العميل')}>
          {messages.map((m) => (
            <div
              key={m.sequence}
              className={`bubble bubble--${m.sender === 'staff' ? 'customer' : 'agent'}`}
              dir="auto"
            >
              <p>{m.text}</p>
              <small>{m.sender === 'staff' ? t('Staff', 'الموظف') : t('Customer', 'العميل')}</small>
            </div>
          ))}
        </div>
      )}
      {claim.closed_by && (
        <p className="good">
          {t('Closed by', 'قفلها')} {claim.closed_by}: {label(OUTCOMES, claim.resolution)}
        </p>
      )}
      {!claim.closed_by && claim.claimed_by !== STAFF_ID && (
        <div className="row">
          <button onClick={() => void run('claim')}>{t('Take this case', 'استلم الشكوى')}</button>
          <p className="muted">
            {claim.claimed_by
              ? t(`${claim.claimed_by} has it.`, `مع ${claim.claimed_by}.`)
              : t('Nobody has it yet.', 'لسه محدش استلمها.')}
          </p>
        </div>
      )}
      {!claim.closed_by && claim.claimed_by === STAFF_ID && (
        <>
          <form
            className="row"
            onSubmit={(event) => {
              event.preventDefault()
              void run('message', { text: message.trim() }, () => setMessage(''))
            }}
          >
            <input
              dir="auto"
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              placeholder={t('Write to the customer. On a call, they hear it.', 'اكتب للعميل. لو في مكالمة هيسمعها.')}
              aria-label={t('Message to the customer', 'رسالة للعميل')}
            />
            <button type="submit" disabled={!message.trim()}>
              {t('Send', 'إرسال')}
            </button>
          </form>
          <p className="eyebrow">{t('Finish', 'إنهاء')}</p>
          <div className="row">
            <select value={outcome} onChange={(e) => setOutcome(e.target.value)} aria-label={t('Outcome', 'النتيجة')}>
              {Object.entries(OUTCOMES).map(([value, name]) => (
                <option key={value} value={value}>
                  {t(...name)}
                </option>
              ))}
            </select>
            <input
              dir="auto"
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              placeholder={t('Final answer the customer sees', 'الرد النهائي اللي العميل هيشوفه')}
              aria-label={t('Final answer', 'الرد النهائي')}
            />
            <input
              dir="auto"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder={t('Internal note (required)', 'ملاحظة داخلية (لازم)')}
              aria-label={t('Staff note', 'ملاحظة الموظف')}
            />
          </div>
          <div className="row">
            <button
              disabled={!note.trim() || !answer.trim()}
              onClick={() =>
                void run('close', {
                  resolution: outcome,
                  note: note.trim(),
                  customer_message: answer.trim(),
                })
              }
            >
              {t('Close case', 'اقفل الشكوى')}
            </button>
            <button
              className="ghost"
              disabled={!note.trim()}
              onClick={() => void run('release', { note: note.trim() }, () => setNote(''))}
            >
              {t('Give it back', 'رجّعها للقايمة')}
            </button>
          </div>
          <p className="muted small">
            {t(
              'Closing records the outcome and tells the customer. It does not move money or stock.',
              'القفل بيسجّل النتيجة ويبلّغ العميل. مش بيحرّك فلوس ولا مخزون.',
            )}
          </p>
        </>
      )}
      {error && <p className="bad">{error}</p>}
    </section>
  )
}
