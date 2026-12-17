// Attach independently measured voice sessions without changing the text benchmark.
import { readFileSync, writeFileSync } from 'node:fs'
import assert from 'node:assert/strict'

const [benchmark, output, ...files] = process.argv.slice(2)
assert(files.length, 'Usage: node docs/evidence/verify-cp8.mjs evaluation.json combined.json cp8-*.json')
const read = path => JSON.parse(readFileSync(path, 'utf8'))
const report = read(benchmark)
assert(Array.isArray(report.trials) && report.voice_metrics === null && report.speech_accuracy === null)
const seen = new Set()
const scores = []
const allowed = new Set(('id caseId speechStart speechEnd partialMs finalMs endpointMs engineMs ' +
  'firstAudioMs playbackMs responseMs detectionMs cancelMs failures confirmation correction reason ' +
  'handoff error wer semantic playback').split(' '))
report.voice_metrics = files.map(file => {
  const { schema, session, language, stt, tts, timeOrigin, turns } = read(file)
  assert.equal(schema, 'cp8.v1')
  assert(typeof session === 'string' && !seen.has(session))
  seen.add(session)
  assert(['en', 'ar'].includes(language))
  assert(['typed', 'scribe_v3_live'].includes(stt) && ['text', 'azure'].includes(tts))
  assert(Number.isFinite(timeOrigin) && Array.isArray(turns) && turns.length)
  const ids = new Set()
  for (const t of turns) {
    assert(typeof t.id === 'string' && !ids.has(t.id))
    ids.add(t.id)
    for (const [key, value] of Object.entries(t)) {
      assert(allowed.has(key), 'Unexpected field in voice export')
      if (/Ms$|^speech|^wer$|^semantic$|^failures$/.test(key)) assert(Number.isFinite(value) && value >= 0)
    }
    if (t.semantic !== undefined) assert(t.semantic <= 1)
    if (t.wer !== undefined || t.semantic !== undefined) {
      scores.push({session, turn:t.id, stt, wer:t.wer, semantic:t.semantic})
    }
  }
  return {schema, session, language, stt, tts, timeOrigin, turns}
})
if (scores.length) report.speech_accuracy = scores
writeFileSync(output, JSON.stringify(report, null, 2), {flag:'wx'})
console.log(files.length, 'sessions attached,', scores.length, 'referenced turns')
