import test from 'node:test'
import assert from 'node:assert/strict'
import { CASE_VIEWS, NAVIGATION_VIEWS, mapViewField, mapViewOptions, mapSelectionWarning, graphIdentity, shortStageLabel } from '../src/processMapOptions.js'

const levels = {
  level1: { populated_events: 10, coverage_pct: 100 },
  level2: { populated_events: 10, coverage_pct: 100 },
  level3: { populated_events: 8, coverage_pct: 80 },
}

test('every case-detail dropdown has a unique backend-supported value', () => {
  assert.deepEqual(CASE_VIEWS.map(v => v.value), ['level1', 'level2', 'level3', 'level3 + activity', 'activity'])
  assert.equal(new Set(CASE_VIEWS.map(v => v.value)).size, 5)
  assert.equal(mapViewField('case'), 'case_granularity')
  assert.equal(mapViewOptions('case', levels).filter(v => v.disabled).length, 0)
})

test('all navigation dropdowns point to navigation_view', () => {
  assert.deepEqual(NAVIGATION_VIEWS.map(v => v.value), ['heuristic business stage', 'application', 'application + activity'])
  assert.equal(mapViewField('navigation'), 'navigation_view')
  assert.ok(mapViewOptions('navigation', {}).every(view => !view.disabled))
})

test('unmapped Level 3 disables misleading dropdown views and explains why', () => {
  const missingLevel3 = { ...levels, level3: { populated_events: 0, coverage_pct: 0 } }
  const options = mapViewOptions('case', missingLevel3)
  assert.equal(options.find(x => x.value === 'level3').disabled, true)
  assert.equal(options.find(x => x.value === 'level3 + activity').disabled, true)
  assert.equal(options.find(x => x.value === 'level2').disabled, false)
  assert.match(mapSelectionWarning('case', 'level3', missingLevel3), /no populated values/)
  assert.match(mapSelectionWarning('case', 'level3', levels), /missing Level 3/)
})

test('graph identity changes with dropdown, node names, edge counts and mode', () => {
  const nodes = [{stage:'L1 / L2', events:1}], edges = [{source:'A',target:'B',count:2}]
  const base = graphIdentity('ds','case','level2',nodes,edges)
  assert.notEqual(base,graphIdentity('ds','case','level3',nodes,edges))
  assert.notEqual(base,graphIdentity('ds','navigation','level2',nodes,edges))
  assert.notEqual(base,graphIdentity('ds','case','level2',[{stage:'L1 / L2 / L3',events:1}],edges))
  assert.notEqual(base,graphIdentity('ds','case','level2',nodes,[{...edges[0],count:3}]))
})

test('deepest part of long Level 3 hierarchy remains visible', () => {
  const full = 'Procure to Pay / Very Long Validation And Supplier Reconciliation and More / Invoice Match Exception Approval'
  const short = shortStageLabel(full, 60)
  assert.ok(short.includes('Invoice Match Exception Approval'))
  assert.ok(short.length <= 60)
})
