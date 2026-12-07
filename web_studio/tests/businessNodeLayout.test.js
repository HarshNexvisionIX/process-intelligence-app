import test from 'node:test'
import assert from 'node:assert/strict'
import {estimateBusinessNodeHeight} from '../src/processGraph.js'

test('a business-definition node is allocated more height than an app-only node',()=>{
  const apps=[{application:'Excel'},{application:'Outlook'}]
  const basic=estimateBusinessNodeHeight({applications:apps,appLines:4})
  const explained=estimateBusinessNodeHeight({applications:apps,appLines:4,businessDefinition:'Staff appear to review quote details in Excel and clarify supplier information by Outlook.'})
  assert.ok(explained>basic)
  assert.ok(explained-basic>=60)
})
test('full definitions and many apps are capped in measured layout height',()=>{
  const apps=Array.from({length:20},(_,i)=>({application:`App ${i}`}))
  const a=estimateBusinessNodeHeight({applications:apps,appLines:4,businessDefinition:'A'.repeat(500)})
  const b=estimateBusinessNodeHeight({applications:apps,appLines:4,businessDefinition:'A'.repeat(5000)})
  assert.equal(a,b)
  assert.ok(estimateBusinessNodeHeight({applications:apps,appLines:8,businessDefinition:'Context'}) > estimateBusinessNodeHeight({applications:apps,appLines:4,businessDefinition:'Context'}))
})
