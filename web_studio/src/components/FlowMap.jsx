import React, {useMemo} from 'react'
import {ReactFlow,Background,Controls,MiniMap,Handle,Position,MarkerType} from '@xyflow/react'
import dagre from 'dagre'
import {shortStageLabel,businessStageLabel} from '../processMapOptions.js'
import {prepareGraphView, dominantRouteView, businessSequenceView, intendedFlowView, estimateBusinessNodeHeight} from '../processGraph.js'

const START='__PL_START__', END='__PL_END__'
const numeric=n=>Number(n||0).toLocaleString()

function BusinessNode({data}) {
  const vertical=data.vertical
  if (data.boundary) return <div className="business-boundary" title={data.label}>
    <Handle type="target" position={vertical?Position.Top:Position.Left}/>
    <span>{data.label}</span>
    <Handle type="source" position={vertical?Position.Bottom:Position.Right}/>
  </div>
  const proposed=data.proposed
  const apps=data.applications||[]
  const visibleApps=apps.slice(0,data.appLines||4)
  const showApps=!proposed&&(data.kind==='case'||data.kind==='inferred')&&apps.length>0
  const businessDefinition=data.kind==='inferred'&&!proposed?String(data.businessDefinition||'').trim():''
  return <div className={'business-stage'+(proposed?' proposed':'')+(data.kind==='inferred'?' inferred':'')+(data.selected?' stage-selected':'')} title={businessDefinition?`${data.fullLabel}\n\nAI-inferred business context: ${businessDefinition}`:data.fullLabel}>
    <Handle type="target" position={vertical?Position.Top:Position.Left}/>
    <div className="business-stage-main">
      <div className="business-stage-count">{proposed?'AI':numeric(data.events)}</div>
      <div className="business-stage-info">
        <div className="business-stage-title">{data.sequenceIndex?`${data.sequenceIndex}. `: ""}{data.label}{data.visitNumber>1 && <span className="stage-revisit"> · revisit {data.visitNumber}</span>}</div>
        <div className="business-stage-subtitle">{proposed?'Hypothesis - not observed':data.kind==='inferred'?`${numeric(data.events)} events · ${Number(data.totalHours||0).toFixed(2)}h · AI-inferred step`:`${numeric(data.cases)} ${data.kind==='case'?'cases':'sessions'} · ${Number(data.totalHours||0).toFixed(2)}h`}</div>
      </div>
    </div>
    {businessDefinition&&<div className="business-stage-definition" title={businessDefinition}>
      <div className="business-stage-definition-label">What happens in this step · AI interpretation</div>
      <div className="business-stage-definition-text">{businessDefinition}</div>
    </div>}
    {showApps&&<div className="business-stage-apps">
      {visibleApps.map((app,i)=><div className="stage-app-row" key={i} title={`${app.application}: ${Number(app.hours||0).toFixed(3)} hours · ${numeric(app.events)} events`}>
        <span>{app.application}</span><b>{Number(app.hours||0).toFixed(2)}h</b>
      </div>)}
      {apps.length>visibleApps.length&&<div className="stage-app-more">+ {apps.length-visibleApps.length} more applications · select node for all</div>}
    </div>}
    {showApps&&data.kind==='case'&&<div className="business-stage-hint">Select to explain work with AI</div>}
    <Handle type="source" position={vertical?Position.Bottom:Position.Right}/>
    <Handle type="source" id="side-out" position={vertical?Position.Right:Position.Bottom} style={{opacity:0}}/>
    <Handle type="target" id="side-in" position={vertical?Position.Right:Position.Bottom} style={{top:vertical?'62%':undefined,left:vertical?undefined:'62%',opacity:0}}/>
  </div>
}
const nodeTypes={business:BusinessNode}

export default function FlowMap({nodes=[],edges=[],boundaries=[],kind='case',detail='',ai=false,nodeCoverage=100,pathCoverage=90,direction='TB',onNodeSelect=null,selectedStage=null,appLines=4,flowMode='dominant',variants=[],processContext='',sequenceOrder=[],intended=null}) {
  const graph=useMemo(()=>{
    const visible=ai?{nodes,edges}:flowMode==='intended'&&kind==='case'&&intended?.order?.length
      ?intendedFlowView(nodes,edges,intended,pathCoverage)
      :flowMode==='sequence'&&kind==='inferred'
      ?businessSequenceView(nodes,edges,{processContext,manualOrder:sequenceOrder})
      :flowMode==='dominant'
      ?dominantRouteView(nodes,edges,boundaries,kind,variants)
      :prepareGraphView(nodes,edges,boundaries,kind,nodeCoverage,pathCoverage)
    const vertical=direction==='TB'
    const chart=new dagre.graphlib.Graph({multigraph:true})
    chart.setGraph({rankdir:direction,ranksep:vertical?115:120,nodesep:vertical?78:55,marginx:55,marginy:48,ranker:'network-simplex'})
    chart.setDefaultEdgeLabel(()=>({}))
    const nodeHeight=(item)=>estimateBusinessNodeHeight({
      applications:item.applications||[],appLines,
      businessDefinition:kind==='inferred'&&!ai?item.business_definition||'':'',
        visitNumber:Number(item._visitNumber||1),
      expanded:!ai&&(kind==='case'||kind==='inferred'),
    })
    const flowNodes=visible.nodes.map((item)=>{
      const id=String(ai?item.id:item._flowId||item.stage)
      chart.setNode(id,{width:vertical?340:340,height:nodeHeight(item)})
      return {id,type:'business',position:{x:0,y:0},data:{
        fullLabel:ai?item.label:item.stage,
        originalStage:ai?item.id:item._originalStage||item.stage,
        label:shortStageLabel(ai?item.label:(kind==='case'?businessStageLabel(item.stage,detail):item.stage),76),
        events:Number(item.events||0), cases:Number(kind==='case'?item.cases:item.sessions||0),
        kind,proposed:ai,vertical,medianSeconds:item.median_event_seconds,
        totalHours:item.hours,applications:item.applications||[], appLines,selected:selectedStage===(item._originalStage||id),
        businessDefinition:kind==='inferred'&&!ai?item.business_definition||'':'',
        visitNumber:Number(item._visitNumber||1),
        sequenceIndex:Number(item._sequenceIndex||0),
      }}
    })
    const includedBoundaryIds=(visible.sequence||visible.intended) && !ai && visible.nodes.length>0
      ?[[START,'Start'],[END,'End']]
      :kind==='case'&&!ai&&visible.nodes.length>0
      ?(visible.dominant
        ?[[START,'Start'],[END,'End']].filter(([id])=>visible.edges.some(e=>e.source===id||e.target===id))
        :[[START,'Start'],[END,'End']])
      :[]
    for (const [id,label] of includedBoundaryIds) {
      chart.setNode(id,{width:78,height:40})
      flowNodes.push({id,type:'business',position:{x:0,y:0},data:{label,boundary:true,vertical}})
    }
    let devIndex=0
    const flowEdges=(visible.edges||[]).filter(e=>e.source&&e.target)
      .map((e,i)=>{
        const isBoundary=e.type==='start'||e.type==='end'||e.type==='intended_start'||e.type==='intended_end'
        const proposedSequence=Boolean(visible.sequence && e.type==='proposed_sequence')
        const intendedEdge=e.type==='intended', deviation=e.type==='deviation'
        const count=Number(e.count??e.transitions??0)
        const color=proposedSequence||intendedEdge?'#3F78D4':deviation?'#D97706':ai?'#7A9EE4':isBoundary?'#94A3B8':'#155EEF'
        const src=String(e.source),dst=String(e.target)
        if (!deviation) chart.setEdge(src,dst,{},'e'+i)   // deviations do not move the intended spine
        return {id:'e'+i,source:src,target:dst,type:visible.dominant||visible.sequence||visible.intended?'smoothstep':'default',
          ...(deviation?{sourceHandle:'side-out',targetHandle:'side-in',pathOptions:{offset:28+18*(devIndex++),borderRadius:14},zIndex:1}:{}),
          label:ai||proposedSequence||(visible.intended&&isBoundary)?'':intendedEdge?`${numeric(count)} observed`:numeric(count),
          markerEnd:{type:MarkerType.ArrowClosed,color,width:16,height:16},
          style:{stroke:color,strokeWidth:visible.dominant?3.2:proposedSequence||intendedEdge?2.6:deviation?1.2+Math.min(3,Math.log10(1+count)):1.5+Math.min(4,Math.log10(1+count)),strokeDasharray:ai||proposedSequence||intendedEdge||(visible.intended&&isBoundary)?'6 5':undefined},
          labelStyle:{fill:'#344B69',fontSize:11,fontWeight:750},
          labelBgStyle:{fill:'#fff',fillOpacity:.94},labelBgPadding:[5,7],labelBgBorderRadius:6}
      })
    dagre.layout(chart)
    for (const n of flowNodes) {
      const pos=chart.node(n.id)
      const w=n.data.boundary?78:340,h=n.data.boundary?40:nodeHeight({applications:n.data.applications,business_definition:n.data.businessDefinition})
      if (pos) n.position={x:pos.x-w/2,y:pos.y-h/2}
    }
    return {flowNodes,flowEdges,visible}
  },[nodes,edges,boundaries,kind,detail,ai,nodeCoverage,pathCoverage,direction,selectedStage,appLines,flowMode,variants,processContext,sequenceOrder,intended])
  if (!nodes.length) return <div className="empty-graph">No stages found. Check the Level 1/2/3 column mappings or choose another view.</div>
  return <div className="flow-container business-flow">
    <ReactFlow nodes={graph.flowNodes} edges={graph.flowEdges} nodeTypes={nodeTypes}
      fitView fitViewOptions={{padding:.16,maxZoom:1.15}} minZoom={.12} maxZoom={1.65}
      nodesDraggable={false} nodesConnectable={false} elementsSelectable={false}
      onNodeClick={(_,node)=>{if (!ai && !node.data.boundary && onNodeSelect) onNodeSelect(node.data.originalStage||node.id)}}>
      <Background gap={24} color="#DFE8F6"/>
      <Controls position="bottom-left" showInteractive={false}/>
      <MiniMap pannable zoomable nodeColor="#D8E8FF" maskColor="rgba(239,245,255,.55)"/>
    </ReactFlow>
    {!ai&&<div className="business-flow-summary">{graph.visible.intended ? <>Intended flow ({graph.visible.source==='approved'?'approved':'proposed from the data'}) · {numeric(graph.visible.routeLength)} stages · {Number(graph.visible.followingPct).toFixed(1)}% of cases ({numeric(graph.visible.followingCases)} of {numeric(graph.visible.cases)}) never go back to an earlier stage · {numeric(graph.visible.deviations)} of {numeric(graph.visible.otherTransitions)} observed deviations shown in orange</> : graph.visible.sequence ? <>Suggested business sequence · {numeric(graph.visible.routeLength)} steps · proposed order, NOT observed transitions{graph.visible.unclassifiedEvents>0?` · ${numeric(graph.visible.unclassifiedEvents)} events unclassified and excluded from this route`:''}</> : graph.visible.dominant ? <>{graph.visible.routeType==='case_variant' ? `Most common path · ${numeric(graph.visible.variantCases)} cases${graph.visible.variantShare?` (${Number(graph.visible.variantShare).toFixed(1)}% of cases)`:''}` : graph.visible.evidenceType==='participant_session' ? 'Strongest navigation route · not a verified case path' : 'Strongest observed transition chain'} · {numeric(graph.visible.routeLength)} displayed steps · {numeric(graph.visible.visibleTransitions)} arrows{graph.visible.truncated?' · long variant shortened':''}</> : <>{numeric(graph.visible.nodes.length)} of {numeric(graph.visible.totalNodes)} stages · {numeric(graph.visible.visibleTransitions)} of {numeric(graph.visible.totalTransitions)} observed transitions</>}</div>}
  </div>
}
