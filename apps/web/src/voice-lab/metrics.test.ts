import { describe, expect, it } from 'vitest'

import { criticalFieldAccuracy, interpretCorrection, normalizeTranscript, semanticFieldAccuracy, wordErrorRate } from './metrics'

describe('voice metrics', () => {
  it('normalizes Arabic digits and letter variants', () => {
    expect(normalizeTranscript('الأوردر ١٢٣٥!')).toBe('الاوردر 1235')
  })

  it('calculates word error rate', () => {
    expect(wordErrorRate('order 123 is late', 'order 123 is late')).toBe(0)
    expect(wordErrorRate('order 123 is late', 'order 124 is late')).toBe(0.25)
  })

  it('scores critical fields independently', () => {
    expect(criticalFieldAccuracy(['6402', 'refund'], 'الأوردر ٦٤٠٢ needs a refund')).toBe(1)
    expect(criticalFieldAccuracy(['6402', 'refund'], 'order 6402')).toBe(0.5)
  })
})

it('distinguishes raw matches from the final replacement', () => {
  const reversed = '١٢٣٥، لا معلش هو ١٢٣٤'
  expect(criticalFieldAccuracy(['1235'], reversed)).toBe(1)
  expect(interpretCorrection(reversed, '1235').correct).toBe(false)
  expect(interpretCorrection('1234 no one two three five', '1235').correct).toBe(true)
  expect(interpretCorrection('1234 or 1235', '1235').needsReview).toBe(true)
  expect(criticalFieldAccuracy(['1235'], '12356')).toBe(0)
  expect(criticalFieldAccuracy(['5821'], 'خمسة تمانية اتنين واحد')).toBe(1)
})

it.each([
  ['4217', 'أربعة آلاف ومائتان وسبعة عشر'],
  ['4217', 'أربعتلاف متين وسبعتاشر'],
  ['4217', 'أربعة آلاف ومئتين وسبعتاشر'],
  ['5821', 'خمسة ثمانية اثنان واحد'],
  ['5821', 'خمسة تمانية اتنين، واحد'],
  ['9046', 'nine zero four six'],
  ['7319', 'seven three one nine'],
  ['three days', '3 days'],
])('recognizes %s in %s without rewriting WER', (field, speech) => {
  expect(semanticFieldAccuracy([field], speech)).toBe(1)
  expect(wordErrorRate(field, speech)).toBeGreaterThan(0)
})

it('rejects near misses, longer numbers and superseded orders', () => {
  expect(semanticFieldAccuracy(['4217'], 'أربعتلاف متين وستاشر')).toBe(0)
  expect(semanticFieldAccuracy(['4217'], 'أربعتلاف متين وسبعتاشر واحد')).toBe(0)
  expect(semanticFieldAccuracy(['1235'], '1235 لا معلش هو 1234', true)).toBe(0)
  expect(semanticFieldAccuracy(['1235'], '١٢٣٤ لأ معلش هو واحد اتنين تلاتة خمسة', true)).toBe(1)
})
