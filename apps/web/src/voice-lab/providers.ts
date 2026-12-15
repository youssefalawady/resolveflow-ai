import { criticalFieldAccuracy, interpretCorrection, semanticFieldAccuracy, wordErrorRate } from './metrics'
import type { ProviderResult, TranscriptUpdate, VoiceTestCase } from './types'

const sampleRate = 16_000
const chunkSamples = 1_600

const delay = (milliseconds: number) => new Promise((resolve) => window.setTimeout(resolve, milliseconds))

export class ProviderError extends Error {}

export function safeMessage(error: unknown) {
  return error instanceof ProviderError ? error.message : 'Recognition failed. Check connectivity and provider configuration.'
}

export async function verifyAuthentication(provider: ProviderResult['provider']) {
  await postJson('/api/voice-lab/tokens/' + provider)
}

async function postJson<T>(path: string): Promise<T> {
  const response = await fetch(path, { method: 'POST' })
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))).detail
    const hint = response.status === 503 ? 'Check local credentials and restart the API.'
      : /\(401\)|\(403\)/.test(detail) ? 'Access denied. Check key, region and permissions.'
      : /\(429\)/.test(detail) ? 'Rate or quota limit reached.'
      : 'Check the API, network and provider status.'
    throw new ProviderError('Token request failed (' + response.status + '). ' + hint)
  }
  const payload = await response.json()
  if (typeof payload?.token !== 'string' || !payload.token.trim()) throw new ProviderError('Invalid token response.')
  return payload as T
}

function resultFor(
  provider: ProviderResult['provider'],
  testCase: VoiceTestCase,
  transcript: string,
  updates: TranscriptUpdate[],
  finalLatencyMs: number | null,
  limitation?: string,
): ProviderResult {
  return {
    provider,
    transcript,
    partialLatencyMs: updates[0]?.elapsedMs ?? null,
    finalLatencyMs,
    wordErrorRate: wordErrorRate(testCase.prompt, transcript),
    criticalFieldAccuracy: criticalFieldAccuracy(testCase.criticalFields, transcript),
    semanticFieldAccuracy: semanticFieldAccuracy(testCase.criticalFields, transcript, testCase.id === 'correction'),
    interpretation: testCase.id === 'correction' ? interpretCorrection(transcript, testCase.criticalFields[0]) : undefined,
    updates,
    limitation,
  }
}

export async function runAzure(
  pcm16: Int16Array,
  testCase: VoiceTestCase,
): Promise<ProviderResult> {
  const SpeechSDK = await import('microsoft-cognitiveservices-speech-sdk')
  const auth = await postJson<{ token: string; region: string }>('/api/voice-lab/tokens/azure')
  const speechConfig = SpeechSDK.SpeechConfig.fromAuthorizationToken(auth.token, auth.region)
  speechConfig.speechRecognitionLanguage = testCase.azureLocale
  const format = SpeechSDK.AudioStreamFormat.getWaveFormatPCM(sampleRate, 16, 1)
  const pushStream = SpeechSDK.AudioInputStream.createPushStream(format)
  const audioConfig = SpeechSDK.AudioConfig.fromStreamInput(pushStream)
  const recognizer = new SpeechSDK.SpeechRecognizer(speechConfig, audioConfig)
  const startedAt = performance.now()
  const updates: TranscriptUpdate[] = []
  const finals: string[] = []
  let finalLatencyMs: number | null = null

  recognizer.recognizing = (_sender, event) => {
    if (event.result.text) updates.push({ text: event.result.text, elapsedMs: Math.round(performance.now() - startedAt) })
  }
  recognizer.recognized = (_sender, event) => {
    if (event.result.reason === SpeechSDK.ResultReason.RecognizedSpeech && event.result.text) {
      finals.push(event.result.text)
      finalLatencyMs = Math.round(performance.now() - startedAt)
    }
  }

  let cancelled = false
  recognizer.canceled = (_, event) => {
    if (event.reason === SpeechSDK.CancellationReason.Error) cancelled = true
  }
  try {
    await new Promise<void>((resolve, reject) => recognizer.startContinuousRecognitionAsync(resolve, reject))
    for (let offset = 0; offset < pcm16.length && !cancelled; offset += chunkSamples) {
      const chunk = pcm16.slice(offset, offset + chunkSamples)
      pushStream.write(chunk.buffer as ArrayBuffer)
      await delay((chunk.length / sampleRate) * 1000)
    }
    pushStream.close()
    await delay(900)
    await new Promise<void>((resolve, reject) => recognizer.stopContinuousRecognitionAsync(resolve, reject))
    if (cancelled) throw new ProviderError('Azure cancelled recognition. Check region, permissions and quota.')
  } finally {
    recognizer.close()
  }
  const transcript = finals.join(' ').trim()
  return resultFor(
    'azure',
    testCase,
    transcript,
    updates,
    finalLatencyMs,
    testCase.language === 'mixed'
      ? 'Azure is intentionally fixed to ar-EG here; its documented continuous language ID cannot switch within one sentence.'
      : undefined,
  )
}

function bytesToBase64(chunk: Int16Array): string {
  const bytes = new Uint8Array(chunk.buffer, chunk.byteOffset, chunk.byteLength)
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  return btoa(binary)
}

export async function runElevenLabs(
  pcm16: Int16Array,
  testCase: VoiceTestCase,
): Promise<ProviderResult> {
  const auth = await postJson<{ token: string }>('/api/voice-lab/tokens/elevenlabs')
  const parameters = new URLSearchParams({
    token: auth.token,
    model_id: 'scribe_v3_live',
    audio_format: 'pcm_16000',
    commit_strategy: 'manual',
    include_language_detection: 'true',
  })
  if (testCase.language === 'mixed') parameters.set('multilang_mode', 'true')
  else parameters.set('language_code', testCase.language)
  const socket = new WebSocket(`wss://api.elevenlabs.io/v1/speech-to-text/realtime?${parameters}`)
  const startedAt = performance.now()
  const updates: TranscriptUpdate[] = []

  let final
  try {
    final = await new Promise<{ transcript: string; latency: number }>((resolve, reject) => {
      const timer = window.setTimeout(() => fail('Connection timed out.'), 10_000)
      let deadline: number
      let next: number
      const clear = () => {
        window.clearTimeout(timer)
        window.clearTimeout(deadline)
        window.clearTimeout(next)
      }
      const fail = (reason: string) => {
        clear()
        reject(new ProviderError(reason))
      }
      const send = (offset: number) => {
        if (socket.readyState !== WebSocket.OPEN) return fail('Connection interrupted.')
        const chunk = pcm16.slice(offset, offset + chunkSamples)
        const commit = offset + chunkSamples >= pcm16.length
        socket.send(JSON.stringify({
          message_type: 'input_audio_chunk', audio_base_64: bytesToBase64(chunk), commit,
        }))
        if (!commit) next = window.setTimeout(() => send(offset + chunkSamples), 100)
      }
      socket.onopen = () => {
        window.clearTimeout(timer)
        deadline = window.setTimeout(() => fail('Transcript timed out.'), 15000 + pcm16.length / 16)
        send(0)
      }
      socket.onerror = socket.onclose = () => fail('Connection closed before final transcript.')
      socket.onmessage = (event: MessageEvent<string>) => {
        try {
          const message = JSON.parse(event.data)
          const elapsedMs = Math.round(performance.now() - startedAt)
          if (message.message_type === 'partial_transcript' && message.text) {
            updates.push({ text: message.text, elapsedMs })
          } else if (message.message_type === 'committed_transcript') {
            clear()
            resolve({ transcript: message.text ?? '', latency: elapsedMs })
          } else if (/error|quota|denied|limit/.test(message.message_type)) {
            fail('Stream rejected. Check access, audio format and quota.')
          }
        } catch {
          fail('Invalid streaming response.')
        }
      }
    })
  } finally {
    socket.close()
  }
  return resultFor('elevenlabs', testCase, final.transcript, updates, final.latency)
}
