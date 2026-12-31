// Exercise the running local Vite proxy. Use only with the hosted provider disabled.
import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'

const base = 'http://127.0.0.1:5173/api/complaints/conversation'
const en = ['My name is Ahmed and my order ID is 12345.', 'The product arrived damaged.']
const ar = ['أنا اسمي أحمد ورقم الأوردر بتاعي 12345.', 'المنتج اللي استلمته كان مكسور.']
const question = 'What is my name and order ID?'
const sample = [
  ['EN', en, question, 'Ahmed'],
  ['AR', ar, 'فاكر رقم الأوردر بتاعي؟', 'أحمد'],
  ['MIX', [ar[0], 'My speaker وصل مكسور'], 'What was my order ID?', 'أحمد'],
  ...[10,25,50,100].map(n => ['L'+n, [...en,...Array.from({length:n-3}, (_,i)=>'follow up '+i)], 'What was my name and order?', 'Ahmed']),
  ['CORRECT', [...en,'Correction: my order ID is 54321.'], 'Which is the correct order?', 'Ahmed'],
  ['LIMIT', [...Array(3).fill('x'.repeat(990)), ...en, ...Array(12).fill('y'.repeat(990))], question, 'Ahmed'],
  ['PRESSURE', [...Array(3).fill('x'.repeat(990)), 'Please call me Ahmed.', 'My order ID is 12345.', ...Array(14).fill('y'.repeat(990))], 'Name and order?', 'Ahmed'],
]
for (const [tag, lines, ask, name] of sample) {
  const id = randomUUID()
  const headers = {'Content-Type':'application/json', 'X-Demo-Customer-Ref':'QA-'+id}
  async function post(route, body, code = 200) {
    const response = await fetch(base+route, {method:'POST',headers,body:JSON.stringify(body)})
    assert.equal(response.status,code)
    return code === 200 ? response.json() : null
  }
  try {
    let result
    for (const [revision,text] of [...lines,ask].entries()) {
      const body = revision ? {state:{conversation_id:id,revision},text} : {first_id:id,text}
      result = await post('',body)
      assert.equal(result.state.revision,revision+1)
      assert.equal(result.case,null)
    }
    const num = tag==='CORRECT' ? '54321' : '12345'
    assert.ok(result.say.includes(name) && result.say.includes(num), tag)
    assert.match(result.say,/verification|نتحقق/)
    assert.equal(result.state.verified_order,null)
    if (tag==='CORRECT') assert.ok(!result.say.includes('12345'))
    const restored = await post('/resume',{conversation_id:id,transcript:true})
    assert.equal(restored.say,result.say)
    assert.equal(restored.transcript.length, Math.min(128,2*(lines.length+1)))
    assert.equal(!!restored.trimmed,lines.length+1>64)
    console.log(tag,result.state.revision,result.say)
  } finally {
    await post('/forget',{conversation_id:id},204)
    await post('/resume',{conversation_id:id},404)
  }
}
