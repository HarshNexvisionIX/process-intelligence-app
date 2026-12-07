import test from 'node:test'
import assert from 'node:assert/strict'
import {dominantRouteView,prepareGraphView} from '../src/processGraph.js'

const nodes=['Intake','Validate','Create','Approve','Send','Rework'].map((stage,i)=>({stage,events:100-i*10,applications:[{application:'Excel',hours:2}]}))
const edges=[
  {source:'Intake',target:'Validate',count:120},
  {source:'Validate',target:'Create',count:110},
  {source:'Create',target:'Approve',count:90},
  {source:'Approve',target:'Send',count:85},
  {source:'Create',target:'Rework',count:65},
  {source:'Rework',target:'Validate',count:60},
  {source:'Validate',target:'Approve',count:54},
]
const boundaries=[{source:'__PL_START__',target:'Intake',count:140,type:'start'},
  {source:'Send',target:'__PL_END__',count:130,type:'end'}]
const originalStage=id=>id.startsWith('__PL_ROUTE_')?null:id

test('dominant case map uses most frequent REAL variant, not an invented concatenation of edges',()=>{
  const variants=[
    {path:'Intake → Validate → Create → Approve → Send',cases:43},
    {path:'Intake → Validate → Create → Rework → Validate → Approve → Send',cases:13},
  ]
  const view=dominantRouteView(nodes,edges,boundaries,'case',variants)
  assert.equal(view.routeType,'case_variant')
  assert.equal(view.variantCases,43)
  assert.deepEqual(view.nodes.map(n=>n.stage),['Intake','Validate','Create','Approve','Send'])
  assert.equal(view.edges.length,6) // 4 transitions plus Start and End
  assert.equal(view.visibleTransitions,4)
  assert.deepEqual(view.edges.slice(0,4).map(e=>e.count),[120,110,90,85])
  for(let i=0;i<4;i++){
    assert.equal(view.edges[i].source,view.nodes[i]._flowId)
    assert.equal(view.edges[i].target,view.nodes[i+1]._flowId)
  }
  assert.equal(new Set(view.nodes.map(n=>n._flowId)).size,5)
})

test('repeated stages in actual variant are rendered as separate visits with one continuous route',()=>{
  const variants=[{path:'Intake → Validate → Create → Rework → Validate → Approve → Send',cases:45}]
  const view=dominantRouteView(nodes,edges,boundaries,'case',variants)
  assert.equal(view.routeType,'case_variant')
  assert.equal(view.nodes.length,7)
  assert.equal(view.nodes[4]._visitNumber,2)
  assert.equal(view.nodes[4]._originalStage,'Validate')
  assert.equal(view.edges.length,8)
  assert.equal(view.edges[4].source,view.nodes[4]._flowId)
  assert.equal(view.edges[4].target,view.nodes[5]._flowId)
})

test('AI-inferred map shows one connected strongest chain instead of branching links',()=>{
  const routeEdges=edges.map(e=>({...e,case_trace_count:0,navigation_count:e.count}))
  const view=dominantRouteView(nodes,routeEdges,[],'inferred')
  assert.equal(view.routeType,'strongest_chain')
  assert.equal(view.evidenceType,'participant_session')
  assert.equal(view.nodes[0].stage,'Intake')
  assert.deepEqual(view.nodes.map(n=>n.stage),['Intake','Validate','Create','Approve','Send'])
  assert.equal(view.edges.length,view.nodes.length-1)
  assert.equal(new Set(view.nodes.map(n=>n.stage)).size,view.nodes.length)
  assert.equal(view.edges.filter(e=>e.type==='start'||e.type==='end').length,0)
})

test('AI-inferred dominant route prefers case-trace counts when case and navigation evidence coexist',()=>{
  const cases=[
    {source:'Intake',target:'Validate',count:130,case_trace_count:40,navigation_count:90},
    {source:'Validate',target:'Create',count:125,case_trace_count:36,navigation_count:89},
    {source:'Create',target:'Approve',count:110,case_trace_count:25,navigation_count:85},
    {source:'Intake',target:'Rework',count:175,case_trace_count:0,navigation_count:175},
  ]
  const view=dominantRouteView(nodes,cases,[],'inferred')
  assert.equal(view.evidenceType,'case_trace')
  assert.deepEqual(view.nodes.map(n=>n.stage),['Intake','Validate','Create','Approve'])
  assert.deepEqual(view.edges.map(e=>e.count),[40,36,25])
})

test('dominant route with no edges never invents connections; all-transitions view is unchanged',()=>{
  const single=dominantRouteView(nodes,[],[],'navigation')
  assert.equal(single.nodes.length,1)
  assert.equal(single.edges.length,0)
  const full=prepareGraphView(nodes,edges,boundaries,'case',100,100)
  assert.equal(full.visibleTransitions,edges.length)
  assert.equal(full.edges.length,edges.length+2)
})

test('long variant is shortened without incorrectly showing End',()=>{
  const more=Array.from({length:23},(_,i)=>({stage:`S${i}`,events:1}))
  const loop=more.slice(1).map((n,i)=>({source:`S${i}`,target:n.stage,count:1}))
  const long=dominantRouteView(more,loop,[],'case',[{path:more.map(n=>n.stage).join(' → '),cases:2}])
  assert.equal(long.nodes.length,18)
  assert.equal(long.truncated,true)
  assert.equal(long.edges.filter(e=>e.type==='end').length,0)
  assert.equal(long.edges.length,18) // 17 normal + Start
})
