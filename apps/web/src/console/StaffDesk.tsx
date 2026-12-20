import { useState } from 'react'

import { staffAction, STAFF_ID, type CaseDetail } from './api'

const OUTCOMES: Record<string, string> = {
  resolved_by_staff: 'Solved by staff',
  customer_contacted: 'Customer contacted',
  no_action_needed: 'No action needed',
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
    <section className="card desk" aria-label="Staff desk">
      <h3>
        🙋 Needs a person <small>{detail.reason}</small>
      </h3>
      {guide && (
        <>
          <p>
            <b>{guide.problem}</b>
          </p>
          <p className="eyebrow">How to solve it</p>
          <ol className="steps">
            {guide.steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
        </>
      )}
      {detail.handoff_note && <p className="handoff">{detail.handoff_note}</p>}
      {messages.length > 0 && (
        <div className="desk__chat" aria-label="Messages with the customer">
          {messages.map((m) => (
            <div
              key={m.sequence}
              className={`bubble bubble--${m.sender === 'staff' ? 'customer' : 'agent'}`}
              dir="auto"
            >
              <p>{m.text}</p>
              <small>{m.sender === 'staff' ? 'Staff' : 'Customer'}</small>
            </div>
          ))}
        </div>
      )}
      {claim.closed_by && (
        <p className="good">
          Closed by {claim.closed_by}: {OUTCOMES[claim.resolution ?? ''] ?? claim.resolution}
        </p>
      )}
      {!claim.closed_by && claim.claimed_by !== STAFF_ID && (
        <div className="row">
          <button onClick={() => void run('claim')}>Take this case</button>
          <p className="muted">
            {claim.claimed_by ? `${claim.claimed_by} has it.` : 'Nobody has it yet.'}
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
              placeholder="Write to the customer. On a call, they hear it."
              aria-label="Message to the customer"
            />
            <button type="submit" disabled={!message.trim()}>
              Send
            </button>
          </form>
          <p className="eyebrow">Finish</p>
          <div className="row">
            <select value={outcome} onChange={(e) => setOutcome(e.target.value)} aria-label="Outcome">
              {Object.entries(OUTCOMES).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
            <input
              dir="auto"
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              placeholder="Final answer the customer sees"
              aria-label="Final answer"
            />
            <input
              dir="auto"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Internal note (required)"
              aria-label="Staff note"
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
              Close case
            </button>
            <button
              className="ghost"
              disabled={!note.trim()}
              onClick={() => void run('release', { note: note.trim() }, () => setNote(''))}
            >
              Give it back
            </button>
          </div>
          <p className="muted small">
            Closing records the outcome and tells the customer. It does not move money or stock.
          </p>
        </>
      )}
      {error && <p className="bad">{error}</p>}
    </section>
  )
}
