import test from 'node:test'
import assert from 'node:assert/strict'
import {suggestedStageOrder,businessSequenceView,dominantRouteView} from '../src/processGraph.js'

const nodes=[
 {stage:'Data Validation and Preparation',events:85,hours:2,sequence_order:1},
 {stage:'PO Request Intake and Communication',events:120,hours:4,sequence_order:3},
 {stage:'PO Creation and Update',events:74,hours:2,sequence_order:2},
 {stage:'Approved PO Communication',events:35,hours:1,sequence_order:5},
 {stage:'Approval and Authorization',events:38,hours:1,sequence_order:4},
 {stage:'Unclassified / SME review',events:16,hours:0.5},
]
const observed=[
 {source:'Data Validation and Preparation',target:'PO Request Intake and Communication',count:319,navigation_count:319,case_trace_count:0},
 {source:'PO Request Intake and Communication',target:'Data Validation and Preparation',count:185,navigation_count:185,case_trace_count:0},
]
const context='The Purchase Requisition to Purchase Order process starts when an RFQ or purchasing request arrives, and finishes after approved PO communication.'

test('PO ordering begins with intake, even if navigation volume and AI ordinals place validation first',()=>{
 const order=suggestedStageOrder(nodes,{processContext:context})
 assert.deepEqual(order,[
  'PO Request Intake and Communication','Data Validation and Preparation',
  'PO Creation and Update','Approval and Authorization','Approved PO Communication',
 ])
})

test('business sequence draws proposed arrows, not fabricated transition counts, and excludes unclassified',()=>{
 const seq=businessSequenceView(nodes,observed,{processContext:context})
 assert.equal(seq.routeType,'business_sequence')
 assert.equal(seq.nodes.length,5)
 assert.equal(seq.nodes[0].stage,'PO Request Intake and Communication')
 assert.deepEqual(seq.nodes.map(n=>n._sequenceIndex),[1,2,3,4,5])
 assert.equal(seq.edges.length,6)
 assert.ok(seq.edges.every(e=>e.type==='proposed_sequence'&&e.proposed===true&&e.count===null))
 assert.equal(seq.edges[0].source,'__PL_START__')
 assert.equal(seq.edges.at(-1).target,'__PL_END__')
 assert.equal(seq.unclassifiedEvents,16)
 assert.equal(seq.totalTransitions,2)
})

test('manual SME order overrides the default without altering node metrics',()=>{
 const manual=['Data Validation and Preparation','PO Request Intake and Communication',
  'PO Creation and Update','Approval and Authorization','Approved PO Communication']
 const view=businessSequenceView(nodes,observed,{processContext:context,manualOrder:manual})
 assert.deepEqual(view.nodes.map(n=>n.stage),manual)
 assert.equal(view.nodes[0].hours,2)
 assert.equal(view.nodes[1].events,120)
 assert.deepEqual(observed.map(e=>e.count),[319,185])
})

test('non-PO process uses AI-assigned business order without applying procurement-specific assumptions',()=>{
 const hr=[{stage:'Payroll activation',sequence_order:3},
  {stage:'Selection and Intake',sequence_order:1},
  {stage:'Offer processing',sequence_order:2}]
 assert.deepEqual(suggestedStageOrder(hr,{processContext:'HR onboarding'}),
  ['Selection and Intake','Offer processing','Payroll activation'])
})

test('observed dominant graph remains an independent evidence-based view',()=>{
 const route=dominantRouteView(nodes,observed,[],'inferred')
 assert.equal(route.routeType,'strongest_chain')
 assert.deepEqual(route.nodes.map(n=>n.stage),[
  'Data Validation and Preparation','PO Request Intake and Communication'])
 assert.deepEqual(route.edges.map(e=>e.count),[319])
})

test('no invented business stage if intake is missing',()=>{
 const partial=nodes.filter(n=>!n.stage.includes('Intake'))
 const result=businessSequenceView(partial,observed,{processContext:context})
 assert.equal(result.nodes.some(n=>n.stage.includes('Intake')),false)
})
