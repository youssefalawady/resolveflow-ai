import { useState } from 'react'
import { demos, type Lang } from './engine'
import { useVoiceCall } from './useVoiceCall'
import './call.css'

export default function CallPage() {
  const { call, start } = useVoiceCall()
  const [lang, setLang] = useState<Lang>('en')
  const [alias, setAlias] = useState('4217')
  const [live, setLive] = useState(false)
  const [agent, setAgent] = useState(false)
  const [consent, setConsent] = useState(false)
  const [text, setText] = useState('')
  const ar = lang === 'ar'
  const tr = (en: string, arabic: string) => (ar ? arabic : en)
  const active = call && !['ERROR', 'COMPLETED', 'HUMAN_CONTROLLED'].includes(call.state)
  const waiting = active && !call.handoff
  function download() {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(call?.export(), null, 2)], { type: 'application/json' }),
    )
    a.download = 'cp8-' + call?.session + '.json'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 500)
  }
  return (
    <main className="call" lang={lang} dir={ar ? 'rtl' : 'ltr'}>
      <header>
        <a href="/">ResolveFlow / 08</a>
        <span>{tr('Real complaint API · Demo data', 'واجهة الشكاوى الفعلية · بيانات تجريبية')}</span>
      </header>
      <h1>{tr('Voice support', 'الدعم الصوتي')}</h1>
      <fieldset disabled={!!active}>
        <div>
          <label>
            {tr('Language', 'اللغة')}{' '}
            <select value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
              <option value="en">English</option>
              <option value="ar">العربية</option>
            </select>
          </label>
          <label>
            {tr('Demo order', 'طلب التجربة')}{' '}
            <select value={alias} onChange={(e) => setAlias(e.target.value)}>
              {Object.entries(demos).map(([id, name]) => (
                <option value={id} key={id}>
                  {id} · {name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label>
          <input
            type="checkbox"
            checked={live}
            onChange={(e) => {
              setLive(e.target.checked)
              setConsent(false)
            }}
          />
          {tr(
            'Live microphone · ElevenLabs STT and Azure speech (may incur charges)',
            'ميكروفون مباشر · تعرف ElevenLabs وصوت Azure (قد تُطبق رسوم)',
          )}
        </label>
        <label>
          <input
            type="checkbox"
            checked={agent}
            onChange={(e) => {
              setAgent(e.target.checked)
              setConsent(false)
            }}
          />
          {tr(
            'Use configured hosted intake agent (optional)',
            'استخدم وكيل الاستقبال السحابي (اختياري)',
          )}
        </label>
        <label>
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          {tr(
            'I consent to the selected services. Use synthetic data only.',
            'أوافق على الخدمات المختارة. استخدم بيانات تجريبية فقط.',
          )}
        </label>
      </fieldset>
      <section aria-live="polite">
        <strong>{call?.state ?? 'IDLE'}</strong> ·{' '}
        {call?.mic ? tr('Mic on', 'الميكروفون يعمل') : tr('Mic off', 'الميكروفون متوقف')}
        {call?.mic && (
          <p>
            {tr('Input level', 'مستوى الصوت')}{' '}
            <meter min={0} max={0.05} value={Math.min(call.level, 0.05)} />{' '}
            {Math.round(call.level * 10000) / 100}%
          </p>
        )}
        {call && (
          <p>
            {tr('Order', 'الطلب')} {call.confirmed ? '✓ ' + call.confirmed : call.candidate || '—'} ·{' '}
            {tr('Recognition failures', 'مرات تعذر الفهم')} {call.failures} · {call.handoff}
          </p>
        )}
        {call?.view && (
          <p>
            {call.view.state} · {call.view.case_id}
          </p>
        )}
        {call?.localIntake && (
          <p>
            {tr(
              'Hosted intake is unavailable. Continuing with local intake.',
              'وكيل الاستقبال السحابي غير متاح. سنكمل فهم الطلب محليًا.',
            )}
          </p>
        )}
        {call?.error && <p role="alert">{call.error}</p>}
      </section>
      <div className="actions">
        <button
          disabled={!consent || !!active}
          onClick={() => {
            setText('')
            start(lang, alias, live, agent, consent)
          }}
        >
          {tr('Start call', 'ابدأ المكالمة')}
        </button>
        <button disabled={!active} onClick={() => call?.stop()}>
          {tr('End call', 'إنهاء')}
        </button>
        <button disabled={!waiting} onClick={() => void call?.askHuman()}>
          {tr('Request staff', 'طلب موظف')}
        </button>
        <button disabled={!call} onClick={download}>
          {tr('Export metrics', 'تصدير القياسات')}
        </button>
      </div>
      <p>
        {live
          ? tr(
              'Use headphones. Say your issue and order digits.',
              'استخدم سماعات. اذكر المشكلة وأرقام الطلب.',
            )
          : tr(
              'Typed test mode · No microphone or speech services',
              'اختبار كتابي بدون ميكروفون أو خدمات صوت',
            )}
      </p>
      <article aria-live="polite">
        {call?.history.map((h, i) => (
          <p key={i} data-role={h.speaker} dir="auto">
            {h.text}
          </p>
        ))}
        <em>{call?.partial}</em>
      </article>
      {!live && (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (waiting) {
              void call?.receive(text)
              setText('')
            }
          }}
        >
          <input
            aria-label="Transcript"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={tr('My order 4217 is late', 'الأوردر ٤٢١٧ اتأخر')}
          />
          <button disabled={!waiting || call?.state === 'PROCESSING'}>{tr('Send turn', 'إرسال')}</button>
        </form>
      )}
    </main>
  )
}
