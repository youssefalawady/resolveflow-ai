// Run with AGENTS_PROVIDER=off. Only generated QA conversations are removed.
import {randomUUID} from 'node:crypto'
import assert from 'node:assert/strict'
const url = 'http://127.0.0.1:5173/api/complaints/conversation'
const tests = [
  ['still','I am still waiting for my delivery.','Ahmed','12345'],
  ['price','Actually 2500 EGP was the price.','Ahmed','12345'],
  ['negation','I meant 54321, not order 12345.','Ahmed','54321'],
  ['ar','قصدي ٥٤٣٢١ مش رقم الطلب ١٢٣٤٥','Ahmed','54321'],
  ['arabicDigits','قصدي ٥٤٣٢١','Ahmed','54321'],
  ['status','My order was damaged.','Ahmed','12345'],
  ['rename','Please call me Mona.','Mona','12345'],
  ['bare','54321','Ahmed','54321'],
]
for(const [label,change,name,id] of tests){
  const key={conversation_id: randomUUID()}
  const headers={'Content-Type':'application/json','X-Demo-Customer-Ref':'QA-'+randomUUID()}
  async function post(path,body,expected=200){
    const r=await fetch(url+path,{method:'POST',headers,body:JSON.stringify(body)})
    assert.equal(r.status,expected)
    return expected===200 ? await r.json() : null
  }
  try{
    await post('',{first_id:key.conversation_id,text:'My name is Ahmed and my order ID is 12345.'})
    await post('',{state:{...key,revision:1},text:change})
    const reply=await post('',{state:{...key,revision:2},text:'What is my name and order ID?'})
    assert.equal(reply.case,null)
    const ok=reply.say.includes('name '+name+'.') && reply.say.includes('number '+id+'.') && reply.say.includes('verification')
    console.log(label,ok?'PASS':'FAIL',reply.say)
    assert.ok(ok, label)
    if(label==='still'){
      await post('',{state:{...key,revision:3},text:'My speaker arrived damaged.'})
      const detail=await post('',{state:{...key,revision:4},text:'فاكر مشكلتي؟'})
      assert.match(detail.say,/speaker/)
      assert.match(detail.say,/تلف/)
      console.log('detail PASS',detail.say)
    }
  } finally {await post('/forget',key,204)}
}
