/** Business-stage visualization filters. Pure functions so each slider is testable.
 * Event totals and transition counts are unaffected by visual filtering.
 */
export function coverageSubset(rows, valueKey, coverage = 100, cap = 32) {
  const ranked = [...(rows || [])].sort((a,b)=>Number(b[valueKey]||0)-Number(a[valueKey]||0)).slice(0, cap)
  if (coverage >= 100) return ranked
  const total = ranked.reduce((sum,row)=>sum+Number(row[valueKey]||0),0)
  let sum=0
  const result=[]
  for (const row of ranked) {
    result.push(row)
    sum += Number(row[valueKey]||0)
    if (total > 0 && sum/total*100 >= coverage) break
  }
  return result
}

export function prepareGraphView(nodes=[],edges=[],boundaries=[],mode='case', nodeCoverage=100,pathCoverage=90) {
  const filteredNodes=coverageSubset(nodes,'events',nodeCoverage,32)
  const keys=new Set(filteredNodes.map(n=>String(n.stage)))
  const allowed=(edges||[]).filter(e=>keys.has(String(e.source))&&keys.has(String(e.target)))
  const filteredEdges=coverageSubset(allowed,'count',pathCoverage,100)
  // Entry/exit edges are intentionally shown independently of path coverage
  // because removing one would make a real case look like it never starts/ends.
  const outline=mode==='case' ? (boundaries||[]).filter(edge=>
    edge.type==='start'?keys.has(String(edge.target)):keys.has(String(edge.source))) : []
  return {
    nodes: filteredNodes,
    edges: [...filteredEdges, ...outline],
    totalNodes: nodes.length,
    totalTransitions: edges.length,
    visibleTransitions: filteredEdges.length,
    filteredCaseBoundaries: outline.length,
  }
}

/** Keep Dagre node heights aligned with visible application rows and the
 * AI business definition inside inferred process-map nodes. This is a layout
 * estimate, not a calculation of event time or process metrics.
 */
export function estimateBusinessNodeHeight({applications=[],appLines=4,businessDefinition='',expanded=true}={}) {
  if (!expanded) return 76
  const appCount=Math.min(Number(appLines)||4,applications.length)
  const appsHeight=applications.length ? appCount*24+(applications.length>appCount?18:0) : 0
  const definition=String(businessDefinition||'').trim()
  // Definition is clamped to six lines in the map; its full text remains in
  // the node tooltip and in the stage details below the graph.
  const defLines=definition ? Math.max(2,Math.min(6,Math.ceil(definition.length/42))) : 0
  const descriptionHeight=definition ? 34+defLines*17 : 0
  return 112+appsHeight+descriptionHeight
}

/**
 * Select a *single connected spine* for the compact process map.
 *
 * When real case variants exist, the most frequent observed complete variant
 * wins. This is stronger evidence than linking the largest independent edges
 * (which could create a path that no individual case actually followed).
 * Revisited stages are rendered as separate VISUAL occurrences of the same
 * underlying stage, avoiding a backward web of arrows. Their application and
 * event totals remain whole-dataset stage totals, not per-variant metrics.
 *
 * Without case variants (AI-inferred or no-case navigation), draw a single
 * strongest connected transition chain. This is a visual heuristic, never a
 * claim of an end-to-end case path or a max-flow network calculation.
 */
export function dominantRouteView(nodes=[], edges=[], boundaries=[], mode='case', variants=[], maxSteps=18) {
  const original = new Map((nodes||[]).map(n=>[String(n.stage),n]))
  const validEdges=(edges||[]).filter(e=>original.has(String(e.source)) && original.has(String(e.target)) &&
    String(e.source)!==String(e.target) && Number(e.count??e.transitions??0)>0)
  const originalCount=validEdges.length
  const stepLimit=Math.max(2,Math.min(32,Number(maxSteps)||18))
  const norm=(s)=>String(s)
  const edgeLookup=new Map()
  for (const edge of validEdges) {
    const key=JSON.stringify([norm(edge.source),norm(edge.target)])
    const previous=edgeLookup.get(key)
    // In a case map there is only one edge per (source,target). For other
    // graphs, prefer the largest recorded weight rather than inventing counts.
    if (!previous || Number(edge.count||0)>Number(previous.count||0)) edgeLookup.set(key,edge)
  }
  const render=(stages, edgeRows, extra={})=>{
    const fullCount=stages.length
    const limited=stages.slice(0,stepLimit)
    const renderedNodes=limited.map((stage,i)=>({
      ...original.get(stage),
      _flowId:`__PL_ROUTE_${i}`,
      _originalStage:stage,
      _visitNumber:stages.slice(0,i+1).filter(s=>s===stage).length,
    }))
    const renderedEdges=limited.slice(1).map((stage,i)=>({
      ...(edgeRows[i]||{}),
      source:renderedNodes[i]._flowId,
      target:renderedNodes[i+1]._flowId,
      count:Number(edgeRows[i]?.count??edgeRows[i]?.transitions??0),
    }))
    const outline=[]
    if (mode==='case' && limited.length>0 && extra.routeType==='case_variant') {
      const count=extra.variantCases||0
      outline.push({source:'__PL_START__',target:renderedNodes[0]._flowId,
        count:count||Number((boundaries||[]).find(e=>e.type==='start' && String(e.target)===limited[0])?.count||0),type:'start'})
      // An abbreviated trace must not be falsely connected to End.
      if (fullCount<=stepLimit) outline.push({source:renderedNodes.at(-1)._flowId,target:'__PL_END__',
        count:count||Number((boundaries||[]).find(e=>e.type==='end' && String(e.source)===limited.at(-1))?.count||0),type:'end'})
    }
    return {nodes:renderedNodes,edges:[...renderedEdges,...outline],
      totalNodes:(nodes||[]).length,totalTransitions:(edges||[]).length,
      visibleTransitions:renderedEdges.length,filteredCaseBoundaries:outline.length,
      dominant:true, routeType:extra.routeType||'strongest_chain',
      variantCases:extra.variantCases||0, evidenceType:extra.evidenceType||'',
      truncated:fullCount>stepLimit, routeLength:renderedNodes.length}
  }
  if (mode==='case') {
    const orderedVariants=[...(variants||[])].sort((a,b)=>Number(b.cases||0)-Number(a.cases||0))
    for (const variant of orderedVariants) {
      const stages=String(variant.path||'').split(' → ').map(s=>s.trim()).filter(Boolean)
      if (!stages.length || stages.some(stage=>!original.has(stage))) continue
      const pathEdges=[]
      let supported=true
      for (let i=1;i<stages.length;i++) {
        const edge=edgeLookup.get(JSON.stringify([stages[i-1],stages[i]]))
        if (!edge && stages[i-1]!==stages[i]) {supported=false;break}
        pathEdges.push(edge||{count:0})
      }
      if (supported) return {...render(stages,pathEdges,{routeType:'case_variant',variantCases:Number(variant.cases||0)}),variantShare:Number(variant.share_pct||0)}
    }
  }
  // Case-linked evidence is preferred when available. If all observed
  // transitions are session navigation, do not silently call them case flows.
  const hasCaseTrace=mode==='inferred' && validEdges.some(e=>Number(e.case_trace_count||0)>0)
  const weighting=(e)=>hasCaseTrace?Number(e.case_trace_count||0)
    :mode==='inferred' && 'navigation_count' in e ?Number(e.navigation_count||0)
    :Number(e.count??e.transitions??0)
  const usable=validEdges.filter(e=>weighting(e)>0).sort((a,b)=>
    weighting(b)-weighting(a) || norm(a.source).localeCompare(norm(b.source)) || norm(a.target).localeCompare(norm(b.target)))
  if (!usable.length) {
    const top=[...(nodes||[])].sort((a,b)=>Number(b.events||0)-Number(a.events||0))[0]
    return top?render([String(top.stage)],[],{routeType:'single_stage',evidenceType:mode==='navigation'?'participant_session':''})
      :{nodes:[],edges:[],totalNodes:0,totalTransitions:0,visibleTransitions:0,dominant:true,routeType:'empty',variantCases:0,routeLength:0}
  }
  // Start with the most frequent directed transition, then extend in each
  // direction using only observed adjacent transitions and never revisit a
  // stage. This ensures only one arrow leaves and enters each displayed node.
  const anchor=usable[0]
  const steps=[norm(anchor.source),norm(anchor.target)]
  const chosen=[anchor]
  const seen=new Set(steps)
  while (steps.length<stepLimit) {
    const previous=usable.find(e=>norm(e.target)===steps[0] && !seen.has(norm(e.source)))
    if (!previous) break
    steps.unshift(norm(previous.source))
    chosen.unshift(previous)
    seen.add(norm(previous.source))
  }
  while (steps.length<stepLimit) {
    const next=usable.find(e=>norm(e.source)===steps.at(-1) && !seen.has(norm(e.target)))
    if (!next) break
    steps.push(norm(next.target))
    chosen.push(next)
    seen.add(norm(next.target))
  }
  return render(steps,chosen.map(e=>({...e,count:weighting(e)})),{routeType:'strongest_chain',evidenceType:hasCaseTrace?'case_trace':mode==='inferred'||mode==='navigation'?'participant_session':''})
}


/** A presentation-only business sequence. It does not change or fabricate the
 * locally measured direct-follow transitions. Nodes without reliable business
 * classification remain available in the detail tables, never forced into a
 * logical path. The user's manual order takes precedence over the AI's.
 */
const UNCLASSIFIED_STAGE='Unclassified / SME review'
const poContext=(context)=>/\b(?:purchase\s+(?:order|requisition)|procurement|pr\s*[-–>]\s*(?:to|2)?\s*po|rfq|po\s+process)\b/i.test(String(context||''))

/** Recognition is intentionally based on stage NAME first, not descriptions,
 * which often mention all other steps and make ordering ambiguous. An order
 * inferred from a PO label overrides an unreliable navigation-based rank.
 */
function poStageRank(name) {
  const s=String(name||'').toLowerCase()
  if (/\b(intake|incoming|request(?:s)?|requisition|rfq|receipt|receive|sourcing)\b/.test(s) &&
      !/\b(approval|approved|send|dispatch|completion|closing)\b/.test(s)) return 0
  if (/\b(approv(?:e|al|ed|ing)|authoriz(?:e|ation)|sign[ -]?off)\b/.test(s)) return 3
  if (/\b(dispatch|send|issu(?:e|ance)|communication|supplier notification|close|closing|completion|handoff|handover)\b/.test(s)) return 4
  if (/\b(validat(?:e|ion|ing)|review|quot(?:e|ation)|compare|comparison|reconcil|check|verif|prepar(?:e|ation))\b/.test(s)) return 1
  if (/\b(creat(?:e|ion)|draft|enter|edit|update|purchase order|po entry|erp|order entry)\b/.test(s)) return 2
  return 5
}

export function suggestedStageOrder(nodes=[],{processContext='',manualOrder=[]}={}) {
  const business=nodes.filter(n=>n && String(n.stage)!==UNCLASSIFIED_STAGE)
  const names=business.map(n=>String(n.stage))
  const completeManual=Array.isArray(manualOrder) && manualOrder.length===names.length &&
    new Set(manualOrder).size===names.length && manualOrder.every(stage=>names.includes(stage))
  if (completeManual) return [...manualOrder]
  const isPO=poContext(processContext)
  return [...business].sort((a,b)=>{
    if(isPO) {
      const first=poStageRank(a.stage)-poStageRank(b.stage)
      if(first!==0) return first
    }
    const aOrder=Number(a.sequence_order||0), bOrder=Number(b.sequence_order||0)
    if(aOrder>0 && bOrder>0 && aOrder!==bOrder) return aOrder-bOrder
    if(aOrder>0 && !bOrder) return -1
    if(bOrder>0 && !aOrder) return 1
    // Stable source order where neither AI nor domain hints establish order.
    return names.indexOf(String(a.stage))-names.indexOf(String(b.stage))
  }).map(n=>String(n.stage))
}

export function businessSequenceView(nodes=[], edges=[], {processContext='',manualOrder=[]}={}) {
  const steps=suggestedStageOrder(nodes,{processContext,manualOrder})
  const lookup=new Map(nodes.map(n=>[String(n.stage),n]))
  const routeNodes=steps.map((stage,i)=>({...lookup.get(stage),_sequenceIndex:i+1}))
  const routeEdges=steps.slice(1).map((target,i)=>({source:steps[i],target,
    type:'proposed_sequence',proposed:true,count:null}))
  // Start and End are proposed boundaries, not observed first/last case events.
  if(steps.length) {
    routeEdges.unshift({source:'__PL_START__',target:steps[0],type:'proposed_sequence',proposed:true,count:null})
    routeEdges.push({source:steps.at(-1),target:'__PL_END__',type:'proposed_sequence',proposed:true,count:null})
  }
  const unclassified=nodes.find(n=>String(n.stage)===UNCLASSIFIED_STAGE)
  return {nodes:routeNodes,edges:routeEdges,sequence:true,routeType:'business_sequence',
    totalNodes:nodes.length,totalTransitions:edges.length,
    visibleTransitions:0,routeLength:steps.length,
    unclassifiedEvents:Number(unclassified?.events||0),
    unclassifiedHours:Number(unclassified?.hours||0),
  }
}

/** Intended flow + observed (case maps): the intended order as the main route (dashed spine, labelled with how
 * many direct transitions were observed on each spine arrow), plus the strongest OBSERVED transitions that leave
 * the intended order (deviations: skips, loops back, other routes), within the path-coverage setting.
 */
export function intendedFlowView(nodes=[], edges=[], intended={}, pathCoverage=90, maxDeviations=15) {
  const lookup=new Map((nodes||[]).map(n=>[String(n.stage),n]))
  const order=(intended?.order||[]).map(String).filter(s=>lookup.has(s))
  const routeNodes=order.map((stage,i)=>({...lookup.get(stage),_sequenceIndex:i+1}))
  const spine=new Set()
  const spineEdges=order.slice(1).map((target,i)=>{
    const source=order[i]; spine.add(source+'\u0000'+target)
    const seen=(intended?.spine||[]).find(e=>String(e.source)===source&&String(e.target)===target)
    return {source,target,type:'intended',count:Number(seen?.observed||0)}
  })
  const inOrder=new Set(order)
  const others=(edges||[]).filter(e=>inOrder.has(String(e.source))&&inOrder.has(String(e.target))&&
    !spine.has(String(e.source)+'\u0000'+String(e.target))&&Number(e.count||0)>0)
  const deviations=coverageSubset(others,'count',pathCoverage,maxDeviations).map(e=>({...e,type:'deviation'}))
  const bounds=order.length?[{source:'__PL_START__',target:order[0],type:'intended_start'},
    {source:order.at(-1),target:'__PL_END__',type:'intended_end'}]:[]
  return {nodes:routeNodes,edges:[...bounds,...spineEdges,...deviations],intended:true,routeLength:order.length,
    totalNodes:(nodes||[]).length,totalTransitions:(edges||[]).length,visibleTransitions:spineEdges.length+deviations.length,
    deviations:deviations.length,otherTransitions:others.length,followingPct:Number(intended?.following_pct||0),
    followingCases:Number(intended?.following_cases||0),cases:Number(intended?.cases||0),source:intended?.source||'data',
    missingStages:(nodes||[]).length-order.length}
}
