import { useEffect, useRef, useState } from 'react'

import { MemoryAudioCapture } from './audio'
import { interpretCorrection } from './metrics'
import { runAzure, runElevenLabs, safeMessage, verifyAuthentication } from './providers'
import { voiceTestCases } from './testCases'
import type { CapturedAudio, HandoffEvent, ProviderName, ProviderResult } from './types'

type Availability = Record<ProviderName, boolean>

type Entry = {
  attemptId: string
  createdAt: string
  testCaseId: string
  clipId: string | null
  durationMs: number | null
  kind: 'recognition' | 'manual correction' | 'simulated interruption' | 'simulated failure'
  provider?: ProviderName
  result?: ProviderResult
  failure?: string
  correction?: string
  interpretation?: ReturnType<typeof interpretCorrection>
  handoff?: HandoffEvent
}

export function VoiceLab() {
  const [consented, setConsented] = useState(false)
  const [testCaseId, setTestCaseId] = useState(voiceTestCases[0].id)
  const [capturing, setCapturing] = useState(false)
  const [audio, setAudio] = useState<CapturedAudio | null>(null)
  const [availability, setAvailability] = useState<Availability>({ azure: false, elevenlabs: false })
  const [history, setHistory] = useState<Entry[]>([])
  const [clipId, setClipId] = useState<string | null>(null)
  const [auth, setAuth] = useState('')
  const [checking, setChecking] = useState(false)
  const [pending, setPending] = useState(false)
  const [running, setRunning] = useState<ProviderName | null>(null)
  const [error, setError] = useState('')
  const [failedAttempts, setFailedAttempts] = useState(0)
  const [handoff, setHandoff] = useState<HandoffEvent | null>(null)
  const [correction, setCorrection] = useState('')
  const [corrections, setCorrections] = useState<string[]>([])
  const capture = useRef<MemoryAudioCapture | null>(null)
  useEffect(() => () => {
    capture.current?.dispose()
  }, [])
  const testCase = voiceTestCases.find((item) => item.id === testCaseId) ?? voiceTestCases[0]

  useEffect(() => {
    fetch('/api/voice-lab/providers')
      .then(async (response) => {
        if (!response.ok) throw new Error('Provider status unavailable')
        return (await response.json()) as { providers: { provider: ProviderName; configured: boolean }[] }
      })
      .then((payload) => {
        setAvailability(
          Object.fromEntries(payload.providers.map((provider) => [provider.provider, provider.configured])) as Availability,
        )
      })
      .catch(() => setError('The local API is unavailable. Start Docker Compose and refresh.'))
  }, [])

  useEffect(() => {
    return () => {
      if (audio) URL.revokeObjectURL(audio.playbackUrl)
    }
  }, [audio])

  const resetTrial = (nextCaseId = testCaseId) => {
    setTestCaseId(nextCaseId)
    setClipId(null)
    setFailedAttempts(0)
    setHandoff(null)
    setCorrection('')
    setCorrections([])
    setError('')
    setAudio(null)
  }

  const toggleCapture = async () => {
    setPending(true)
    setError('')
    try {
      if (capturing) {
        const recorded = await capture.current!.stop()
        setClipId(crypto.randomUUID())
        setAudio(recorded)
        setCapturing(false)
        return
      }
      if (!consented) throw new Error('Tick the consent box before recording.')
      resetTrial()
      capture.current = new MemoryAudioCapture()
      await capture.current.start()
      setCapturing(true)
    } catch (cause) {
      setCapturing(false)
      setError(cause instanceof Error ? cause.message : 'Microphone capture failed')
    } finally {
      setPending(false)
    }
  }

  const record = (event: Omit<Entry, 'attemptId' | 'createdAt' | 'testCaseId' | 'clipId' | 'durationMs'>) => {
    const entry = {
      attemptId: crypto.randomUUID(), createdAt: new Date().toISOString(),
      testCaseId, clipId, durationMs: audio?.durationMs ?? null, ...event,
    }
    setHistory(current => [...current, entry])
  }

  const checkAuth = async () => {
    setChecking(true)
    const messages = await Promise.all((['azure', 'elevenlabs'] as const).map(async provider => {
      if (!availability[provider]) return provider + ' missing configuration'
      try {
        await verifyAuthentication(provider)
        return provider + ' token issued'
      } catch (cause) {
        return provider + ' ' + safeMessage(cause)
      }
    }))
    setAuth(messages.join(' · '))
    setChecking(false)
  }

  const runProviders = async (...providers: ProviderName[]) => {
    if (!audio || !consented) return
    for (const provider of providers) {
      setRunning(provider)
      try {
        const run = provider === 'azure' ? runAzure : runElevenLabs
        const result = await run(audio.pcm16, testCase)
        record({ kind: 'recognition', provider, result,
          failure: result.transcript.trim() ? undefined : 'No speech recognized' })
      } catch (cause) {
        record({ kind: 'recognition', provider, failure: safeMessage(cause) })
      }
    }
    setRunning(null)
  }
  const busy = pending || capturing || running !== null || checking

  const recordFailedAttempt = () => {
    const next = Math.min(2, failedAttempts + 1)
    setFailedAttempts(next)
    if (next === 2) {
      const event: HandoffEvent = {
        type: 'human_handoff_requested',
        reason: 'recognition_failed_twice',
        attempt_count: 2,
        test_case_id: testCase.id,
        created_at: new Date().toISOString(),
      }
      setHandoff(event)
      record({ kind: 'simulated failure', handoff: event })
    } else record({ kind: 'simulated failure' })
  }

  const addCorrection = () => {
    if (!correction.trim()) return
    record({ kind: 'manual correction', correction: correction.trim(),
      interpretation: testCase.id === 'correction' ? interpretCorrection(correction, testCase.criticalFields[0]) : undefined })
    setCorrections((current) => [...current, correction.trim()])
    setCorrection('')
  }

  const speakReply = () => {
    speechSynthesis.cancel()
    const reply = testCase.language === 'en' ? 'I heard you. Please confirm the order number.' : 'سمعتك. من فضلك أكد رقم الأوردر.'
    speechSynthesis.speak(new SpeechSynthesisUtterance(reply))
  }

  const exportMeasurements = () => {
    const payload = {
      schema_version: 2,
      created_at: new Date().toISOString(),
      testCases: voiceTestCases,
      attempts: history,
      note: 'No raw audio is included.',
    }
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `voice-lab-${Date.now()}.json`
    link.click()
    URL.revokeObjectURL(url)
  }

  return (
    <main className="voice-shell">
      <section className="voice-lab" aria-labelledby="voice-title">
        <a className="back-link" href="/">← Foundation</a>
        <p className="eyebrow">Checkpoint 3 · Disposable experiment</p>
        <h1 id="voice-title">Voice feasibility lab</h1>
        <p className="hero__summary">Record one consented clip in memory, replay the exact same audio to both providers, and compare fields and latency.</p>

        <div className="privacy-banner"><strong>Privacy:</strong> Running a provider sends it your audio and may use credits. Verify authentication requests tokens only. Export before refreshing or closing this tab. JSON includes transcripts, never audio.</div>

        <div className="lab-grid">
          <section className="lab-card">
            <span className="step-number">01</span>
            <h2>Choose and record</h2>
            <label className="field-label" htmlFor="test-case">Consented test sentence</label>
            <select id="test-case" value={testCaseId} onChange={(event) => resetTrial(event.target.value)} disabled={busy}>
              {voiceTestCases.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
            </select>
            <blockquote lang={testCase.language === 'en' ? 'en' : 'ar'} dir={testCase.language === 'en' ? 'ltr' : 'rtl'}>{testCase.prompt}</blockquote>
            <p className="muted">Check: {testCase.purpose}. Critical fields: {testCase.criticalFields.join(', ')}</p>
            <label className="consent-row"><input type="checkbox" disabled={busy} checked={consented} onChange={(event) => setConsented(event.target.checked)} /> I consent to recording this test sentence in browser memory.</label>
            <button className={capturing ? 'danger-button' : 'primary-button'} onClick={toggleCapture} disabled={pending || (!capturing && (!consented || busy))}>{capturing ? 'Stop recording' : 'Start recording'}</button>
            {audio && <div className="audio-review"><audio controls src={audio.playbackUrl} /><span>{(audio.durationMs / 1000).toFixed(1)} seconds</span></div>}
          </section>

          <section className="lab-card">
            <span className="step-number">02</span>
            <h2>Replay and compare</h2>
            <button disabled={busy} onClick={checkAuth}>Verify authentication</button>
            <p role="status">{auth}</p>
            <button className="primary-button" disabled={busy || !consented || !audio || !availability.azure || !availability.elevenlabs}
              onClick={() => runProviders('azure', 'elevenlabs')}>Run Both Providers</button>
            <div className="provider-actions">
              {(['azure', 'elevenlabs'] as const).map((provider) => (
                <button key={provider} onClick={() => runProviders(provider)} disabled={!audio || !availability[provider] || busy || !consented}>
                  {running === provider ? 'Running…' : `Run ${provider === 'azure' ? 'Azure' : 'ElevenLabs'}`}
                  <small>{availability[provider] ? 'configured' : 'needs local key'}</small>
                </button>
              ))}
            </div>
            <h3>Experiment history ({history.length})</h3>
            {history.map(({ attemptId, testCaseId, provider, result, failure, kind, correction, interpretation = result?.interpretation }) => (
              <article className="result-card" key={attemptId}>
                <strong>{testCaseId} · {provider ?? kind}</strong>
                <small style={{ display: 'block', overflowWrap: 'anywhere' }}>{attemptId}</small>
                {failure && <p role="alert">{failure}</p>}
                {correction && <p>{correction}</p>}
                {interpretation && (
                  <p>Interpreted order {interpretation.selected ?? 'unknown'} · {interpretation.needsReview ? 'review' : interpretation.correct ? 'correct' : 'incorrect'}</p>
                )}
                {result && <>
                <p>{result.transcript}</p>
                <dl><div><dt>Raw field matches</dt><dd>{Math.round(result.criticalFieldAccuracy * 100)}%</dd></div><div><dt>Semantic fields</dt><dd>{result.semanticFieldAccuracy === undefined ? '—' : Math.round(result.semanticFieldAccuracy * 100) + '%'}</dd></div><div><dt>WER</dt><dd>{result.wordErrorRate.toFixed(2)}</dd></div><div><dt>First partial</dt><dd>{result.partialLatencyMs ?? '—'} ms</dd></div><div><dt>Final</dt><dd>{result.finalLatencyMs ?? '—'} ms</dd></div></dl>
                {result.limitation && <small>{result.limitation}</small>}
                </>}
              </article>
            ))}
          </section>

          <section className="lab-card">
            <span className="step-number">03</span>
            <h2>Correction and simulated handoff</h2>
            <div className="inline-field"><input aria-label="Correct transcript" value={correction} onChange={(event) => setCorrection(event.target.value)} placeholder="Type the corrected words" /><button onClick={addCorrection}>Record correction</button></div>
            {corrections.length > 0 && <p className="muted">Recorded corrections: {corrections.join(' · ')}</p>}
            <div className="two-way"><button onClick={speakReply}>Play browser reply</button><button onClick={() => { speechSynthesis.cancel(); record({ kind: 'simulated interruption' }) }}>Simulate interruption</button></div>
            <button className="danger-button" onClick={recordFailedAttempt} disabled={failedAttempts >= 2}>Simulate · Mark recognition attempt failed ({failedAttempts}/2)</button>
            {handoff && <pre className="event-output" aria-label="Structured handoff event">{JSON.stringify(handoff, null, 2)}</pre>}
          </section>
        </div>

        {error && <p className="error-message" role="alert">{error}</p>}
        <div className="lab-footer"><button onClick={exportMeasurements} disabled={!history.length || !!running}>Export all measurements (JSON)</button><span>Includes failed attempts and simulations.</span></div>
      </section>
    </main>
  )
}
