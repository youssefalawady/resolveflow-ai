const arabicDiacritics = /[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]/g
const punctuation = /[^\p{L}\p{N}\s]/gu
const digitMap: Record<string, string> = {
  '٠': '0',
  '١': '1',
  '٢': '2',
  '٣': '3',
  '٤': '4',
  '٥': '5',
  '٦': '6',
  '٧': '7',
  '٨': '8',
  '٩': '9',
}

export function normalizeTranscript(value: string): string {
  return value
    .replace(/[٠-٩]/g, (digit) => digitMap[digit])
    .replace(arabicDiacritics, '')
    .replace(/[أإآ]/g, 'ا')
    .replace(/ى/g, 'ي')
    .replace(/ة/g, 'ه')
    .toLocaleLowerCase()
    .replace(punctuation, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function editDistance(reference: string[], hypothesis: string[]): number {
  const previous = Array.from({ length: hypothesis.length + 1 }, (_, index) => index)
  for (let row = 1; row <= reference.length; row += 1) {
    const current = [row]
    for (let column = 1; column <= hypothesis.length; column += 1) {
      const substitution = previous[column - 1] + (reference[row - 1] === hypothesis[column - 1] ? 0 : 1)
      current[column] = Math.min(previous[column] + 1, current[column - 1] + 1, substitution)
    }
    previous.splice(0, previous.length, ...current)
  }
  return previous[hypothesis.length]
}

export function wordErrorRate(reference: string, hypothesis: string): number {
  const referenceWords = normalizeTranscript(reference).split(' ').filter(Boolean)
  const hypothesisWords = normalizeTranscript(hypothesis).split(' ').filter(Boolean)
  if (referenceWords.length === 0) return hypothesisWords.length === 0 ? 0 : 1
  return editDistance(referenceWords, hypothesisWords) / referenceWords.length
}

const digitWords: Record<string, string> = {
  zero: '0', one: '1', two: '2', three: '3', four: '4', five: '5',
  six: '6', seven: '7', eight: '8', nine: '9',
  صفر: '0', واحد: '1', اتنين: '2', اثنان: '2', اثنين: '2', تلاته: '3', ثلاثه: '3',
  اربعه: '4', خمسه: '5', سته: '6', سبعه: '7', تمانيه: '8', ثمانيه: '8', تسعه: '9',
}

// Limited to four-digit lab IDs. Keep cardinal parsing separate from WER.
const hundreds: Record<string, number> = {
  ميه: 100, مئه: 100, مائه: 100, متين: 200, ميتين: 200, مائتان: 200, مئتان: 200,
  مائتين: 200, مئتين: 200, تلتميه: 300, اربعمائه: 400, خمسمائه: 500,
  ستمائه: 600, سبعمائه: 700, ثمانمائه: 800, تسعمائه: 900,
}
const teens: Record<string, number> = {
  عشره: 10, حداشر: 11, اتناشر: 12, تلتاشر: 13, اربعتاشر: 14, خمستاشر: 15,
  ستاشر: 16, سبعتاشر: 17, تمنتاشر: 18, تسعتاشر: 19,
}

function arabicCardinals(text: string) {
  const expanded = text
    .replace(/(^| )(تلات|اربع|خمس|ست|سبع|تمان|تسع)تلاف(?= |$)/g, '$1$2ه الاف')
    .replace(/(^| )و?(احد|اثنا|ثلاثه|اربعه|خمسه|سته|سبعه|ثمانيه|تسعه) عشر(?= |$)/g,
      (_, space, word) => space + (10 + Number(digitWords[word] ?? (word === 'احد' ? 1 : 2))))
  return expanded.replace(
    /(^| )(\S+) الاف (?:و(?!احد) ?)?(\S+) (?:و(?!احد) ?)?(\S+)(?= |$)/g,
    (original, space, thousands, hundred, tail) => {
      const high = Number(digitWords[thousands])
      const low = Number(teens[tail] ?? digitWords[tail] ?? tail)
      if (!(high >= 1 && high <= 9 && hundreds[hundred] >= 100 && low >= 0 && low < 100)) return original
      return space + (high * 1000 + hundreds[hundred] + low)
    },
  )
}

function orderCandidates(text: string) {
  return normalizeTranscript(text).split(' ')
    .map(word => Object.hasOwn(digitWords, word) ? digitWords[word] : word)
    .join(' ').replace(/(\d) (?=\d)/g, '$1')
    .split(' ').filter(word => /^\d+$/.test(word))
}

// The lab's correction prompt gives the replacement last. Ambiguous turns need review.
export function interpretCorrection(text: string, expected: string) {
  const normalized = normalizeTranscript(text)
  const parts = normalized.split(/ (?:لا|معلش|اقصد|no|sorry|actually|i mean) /)
  const candidates = orderCandidates(arabicCardinals(parts.at(-1) ?? ''))
  const selected = candidates.length === 1 ? candidates[0] : null
  return { selected, correct: selected === expected, needsReview: !selected || !/^\d{4}$/.test(selected) }
}

export function criticalFieldAccuracy(fields: string[], transcript: string): number {
  if (fields.length === 0) return 1
  const normalized = ' ' + normalizeTranscript(transcript) + ' '
  const numbers = orderCandidates(transcript)
  return fields.filter(field => /^\d+$/.test(field)
    ? numbers.includes(field)
    : normalized.includes(' ' + normalizeTranscript(field) + ' ')).length / fields.length
}

export function semanticFieldAccuracy(fields: string[], transcript: string, correction = false) {
  if (correction) return Number(interpretCorrection(transcript, fields[0]).correct)
  return criticalFieldAccuracy(fields, arabicCardinals(normalizeTranscript(transcript)).replace(/\b3 days\b/g, 'three days'))
}
