import test from 'node:test'
import assert from 'node:assert/strict'
import {coverageSubset,prepareGraphView} from '../src/processGraph.js'
const nodes=[{stage:'A',events:50},{stage:'B',events:30},{stage:'C',events:20}]
const edges=[{source:'A',target:'B',count:70},{source:'B',target:'C',count:20},{source:'C',target:'A',count:10}]
const boundaries=[{source:'__PL_START__',target:'A',count:3,type:'start'},{source:'C',target:'__PL_END__',count:3,type:'end'}]
test('node coverage uses cumulative event share',()=>{
 assert.equal(coverageSubset(nodes,'events',50).length,1)
 assert.equal(coverageSubset(nodes,'events',75).length,2)
 assert.equal(coverageSubset(nodes,'events',100).length,3)
})
test('path coverage selects frequent transitions and boundaries independently',()=>{
 const x=prepareGraphView(nodes,edges,boundaries,'case',100,75)
 assert.equal(x.visibleTransitions,2)
 assert.equal(x.filteredCaseBoundaries,2)
 assert.equal(x.edges.length,4)
 const y=prepareGraphView(nodes,edges,boundaries,'case',50,100)
 assert.equal(y.nodes.length,1)
 assert.equal(y.visibleTransitions,0)
 assert.equal(y.filteredCaseBoundaries,1)
})
test('no-case navigation cannot receive case boundaries',()=>{
 const x=prepareGraphView(nodes,edges,boundaries,'navigation',100,100)
 assert.equal(x.filteredCaseBoundaries,0)
 assert.equal(x.edges.length,3)
})
test('business stage shows selected hierarchy leaf without using activity alias', async()=>{
 const {businessStageLabel}=await import('../src/processMapOptions.js')
 assert.equal(businessStageLabel('HR Onboarding / Candidate Intake and Offer Processing','level2'),'Candidate Intake and Offer Processing')
 assert.equal(businessStageLabel('HR Onboarding / Candidate Intake and Offer Processing / Offer issue','level3'),'Offer issue')
 assert.equal(businessStageLabel('HR Onboarding / Candidate Intake and Offer Processing / Offer issue · Click button','level3 + activity'),'Offer issue · Click button')
})
