import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { semanticFieldAccuracy, wordErrorRate } from '../../apps/web/src/voice-lab/metrics.ts'
import { voiceTestCases } from '../../apps/web/src/voice-lab/testCases.ts'

const raw = readFileSync(new URL('./checkpoint-3/measurements.json', import.meta.url))
assert.equal(createHash('sha256').update(raw).digest('hex'),
  'b29293300e57a020a49c5548c3320c45b8c240d022db5e3f0d3548296628f9fe')
const { attempts, testCases } = JSON.parse(raw)
assert.deepEqual(testCases, voiceTestCases)
assert.equal(attempts.length, 14)
assert.equal(new Set(attempts.map(a => a.attemptId)).size, 14)
assert.equal(new Set(attempts.map(a => a.clipId)).size, 7)
const mean = values => values.reduce((a, b) => a + b, 0) / values.length
for (const provider of ['azure', 'elevenlabs']) {
  const scores = testCases.map(({ id, prompt, criticalFields }) => {
    const pair = attempts.filter(a => a.testCaseId === id)
    assert.equal(pair.length, 2)
    assert.ok(pair[0].clipId && pair[0].durationMs > 0)
    assert.equal(pair[0].clipId, pair[1].clipId)
    assert.equal(pair[0].durationMs, pair[1].durationMs)
    const attempt = pair.find(a => a.provider === provider)
    assert.ok(attempt && !attempt.failure)
    const r = attempt.result
    assert.equal(r.provider, provider)
    assert.ok(r.transcript.trim() && r.finalLatencyMs >= r.partialLatencyMs)
    assert.equal(r.partialLatencyMs, r.updates[0].elapsedMs)
    assert.equal(wordErrorRate(prompt, r.transcript), r.wordErrorRate)
    const semantic = semanticFieldAccuracy(criticalFields, r.transcript, id === 'correction')
    return { ...r, semantic, matched: semantic * criticalFields.length }
  })
  const matched = scores.reduce((sum, row) => sum + row.matched, 0)
  assert.equal(matched, provider === 'azure' ? 10 : 11)
  console.log(provider, { matched })
  for (const key of ['wordErrorRate', 'criticalFieldAccuracy', 'semantic', 'partialLatencyMs', 'finalLatencyMs']) {
    console.log(key, mean(scores.map(row => row[key])))
  }
}
