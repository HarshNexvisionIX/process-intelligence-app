import React, {useEffect, useState} from 'react'
import {AlertTriangle, ArrowDownToLine, CheckCircle2, Eye, GitBranch, LoaderCircle, PlayCircle, ShieldCheck, Sparkles, UserRound} from 'lucide-react'
import FlowMap from './FlowMap.jsx'
import {api,downloadJson} from '../api.js'
import StageInsightPanel from './StageInsightPanel.jsx'
import {useExactRequest, ExactRequest, ApproveSend, reviewerName} from './StudioAI.jsx'
import '../styles/ai-discovery.css'

const fmt = (n,places=0) => Number(n||0).toLocaleString(undefined,{maximumFractionDigits:places})
const pct = v => `${fmt(100*Number(v||0),1)}%`

/* No case ID (or too little of it): the business process map comes from this app's work catalogue.
   1 design   - the AI proposes stages, steps and Level 4 activities from masked work patterns (+ your description)
   2 review   - you approve the stages and steps by name
   3 classify - the AI links the remaining patterns to a step (masked, approved by name)
   4 apply    - the approved steps become the process's steps; every screen is linked; the analysis runs locally */
export default function AIDiscoveryPage({analysis,datasetId,onRefresh}) {
  const route=analysis.process_discovery_route||{}
  const job=analysis.job||{}
  const [businessContext,setBusinessContext]=useState('')
  const [savedText,setSavedText]=useState('')
  const [cat,setCat]=useState(null)
  const [prepared,setPrepared]=useState(false)
  const [busy,setBusy]=useState(false)
  const [running,setRunning]=useState('')
  const [error,setError]=useState('')
  const [direction,setDirection]=useState('TB')
  const [appLines,setAppLines]=useState(4)
  const [flowMode,setFlowMode]=useState('sequence')
  const [by,setBy]=useState(reviewerName)
  const [map,setMap]=useState(null)
  const [catLoading,setCatLoading]=useState(false)
  const loadCat=()=>{setCatLoading(true);return api.catalogue(datasetId).then(setCat).catch(e=>setError(e.message)).finally(()=>setCatLoading(false))}
  useEffect(()=>{if(job.process)loadCat()},[datasetId,job.process])
  // what was already done for this dataset comes back after a reload or a page change: the business context text
  // and the prepared (and approved) design request
  useEffect(()=>{
    if(!job.process)return
    api.description(datasetId).then(d=>{setBusinessContext(d.text||'');setSavedText(d.text||'')}).catch(()=>{})
    api.packages(datasetId,'catalogue_design').then(d=>{if((d.packages||[]).length)setPrepared(true)}).catch(()=>{})
  },[datasetId,job.process])
  const done=Boolean(analysis.ai?.ready)
  // one step opened at Level 4: its measured activities (with summaries) and the AI explanation of the step
  const [l4,setL4]=useState(null)
  // Level 2 (stages), Level 3 (steps) or Level 4 (the activities inside one step)
  const [level,setLevel]=useState('step'),[lvStep,setLvStep]=useState('')
  useEffect(()=>{if(done)api.ncMap(datasetId,level,level==='activity'?lvStep:'').then(m=>{setMap(m);if(level==='activity'&&m?.step&&m.step!==lvStep)setLvStep(m.step)}).catch(()=>setMap(null))},[datasetId,done,analysis.ai?.fingerprint,level,lvStep])
  const design=useExactRequest(datasetId,'catalogue_design',()=>api.designPrepare(datasetId),[],prepared&&Boolean(job.process))
  const classify=useExactRequest(datasetId,'catalogue_classify',()=>api.classifyPrepare(datasetId),[cat?.codebook_by,cat?.codebook?.stages?.length],Boolean(cat?.codebook_by))
  async function prepare(){
    setBusy(true);setError('')
    try{
      if(!job.process)throw new Error('Save the Business context (process name, documents or reason) in Data & Settings first.')
      const text=businessContext.trim()
      if(text!==savedText){await api.saveDescription(datasetId,text);setSavedText(text)}
      if(prepared)await design.reload();else setPrepared(true)
      await loadCat()
    }catch(e){setError(e.message)}finally{setBusy(false)}
  }
  async function generateDesign(){await api.designGenerate(datasetId);await loadCat()}
  async function approveSteps(){
    setBusy(true);setError('')
    try{await api.codebook(datasetId,{codebook:cat.codebook,by:by.trim()});await loadCat()}catch(e){setError(e.message)}finally{setBusy(false)}
  }
  async function generateClassify(){await api.classifyGenerate(datasetId);await loadCat()}
  async function runOnly(){
    setBusy(true);setError('');setRunning('Running the analysis locally…')
    try{
      await api.runStart(datasetId)
      for(;;){await new Promise(r=>setTimeout(r,1500));const s=await api.runStatus(datasetId);if(!s.running){if(s.ok===false)throw new Error(s.message||'The analysis stopped.');break}setRunning(s.message||'Running the analysis locally…')}
      setRunning('Building the readout facts…')
      await onRefresh()
    }catch(e){setError(e.message)}finally{setBusy(false);setRunning('')}
  }
  async function applyAndRun(){
    setBusy(true);setError('');setRunning('Linking every screen to its approved step…')
    try{
      await api.catalogueApply(datasetId,{by:by.trim(),overrides:{}})
      setRunning('Running the analysis locally…')
      await api.runStart(datasetId)
      for(;;){await new Promise(r=>setTimeout(r,1500));const s=await api.runStatus(datasetId);if(!s.running){if(s.ok===false)throw new Error(s.message||'The analysis stopped.');break}setRunning(s.message||'Running the analysis locally…')}
      setRunning('Building the readout facts…')
      await onRefresh()
    }catch(e){setError(e.message)}finally{setBusy(false);setRunning('')}
  }
  const cb=cat?.codebook
  const steps=(cb?.stages||[]).flatMap(st=>(st.steps||[]).map(sp=>({...sp,stage:st.name})))
  const stepOrder=steps.map(s=>s.name)
  const order=level==='stage'?(cb?.stages||[]).map(st=>st.name)
    :level==='activity'?((steps.find(s=>s.name===(map?.step||lvStep))?.activities||[]).map(a=>a.name).filter(a=>(map?.nodes||[]).some(n=>n.id===a)).concat((map?.nodes||[]).map(n=>n.id)).filter((x,i,a)=>a.indexOf(x)===i))
    :stepOrder
  const l4Step=lvStep||map?.steps?.[0]||''
  useEffect(()=>{setL4(null);if(done&&l4Step)api.stepPanel(datasetId,l4Step).then(setL4).catch(()=>setL4(null))},[datasetId,done,l4Step,analysis.ai?.fingerprint])
  const l4Apps=(l4?.apps||[]).map(a=>({application:a.app,hours:a.hours,events:a.events||0}))
  const levelNoun=level==='stage'?'stages':level==='activity'?'activities':'steps'
  const nodes=(map?.nodes||[]).filter(n=>!n.boundary&&!n.missing&&!String(n.id).startsWith('__')).map(n=>({stage:n.id,events:n.events||0,hours:n.hours||0,
    sequence_order:order.indexOf(n.id)+1||0,applications:(n.apps||[]).map(a=>({application:a.app,hours:a.hours,events:a.events||0}))}))
  const ids=new Set(nodes.map(n=>n.stage))
  const edges=(map?.edges||[]).filter(e=>ids.has(e.source)&&ids.has(e.target)).map(e=>({source:e.source,target:e.target,count:e.count||0}))
  return <div className="discovery-workspace">
    <div className="workspace-header"><div className="workspace-kicker">02 / PROCESS DISCOVERY · COVERAGE GATE</div>
      <h1>AI-assisted business process map</h1>
      <p>Case IDs cover less than {fmt(route.threshold_pct)}% of the rows, so a case map would be unreliable. Instead, ProcessLens groups the work into patterns locally, the AI proposes the business stages and steps from masked patterns, you approve them, and every hour is then measured locally.</p></div>
    <div className="discovery-kpis">
      <div><span>Complete L1/L2/L3 events</span><strong>{fmt(route.complete_hierarchy_pct,2)}%</strong></div>
      <div><span>Rows with a case ID{job.source_case_column?` (${job.source_case_column})`:''}</span><strong>{fmt(job.source_case_cover_pct ?? analysis.overview?.case_event_coverage_pct,1)}%</strong></div>
      <div><span>Minimum for a case map</span><strong>{fmt(route.threshold_pct)}%</strong></div>
      <div><span>Events analyzed</span><strong>{fmt(route.total_events)}</strong></div>
    </div>
    <div className="discovery-alert"><AlertTriangle size={18}/><p><strong>Why AI discovery is used:</strong> this app's rule needs case IDs on at least {fmt(route.threshold_pct)}% of the rows for a case-based map. Business steps are AI proposals until you approve them; application hours and transitions are computed locally, and session-based movements are not verified case sequences.</p></div>
    {!job.process&&<div className="discovery-alert"><AlertTriangle size={18}/><p>Save the <b>Business context</b> in Data &amp; Settings first (process name, and documents or why there are none).</p></div>}
    {job.approved_steps>0&&!done&&<div className="discovery-alert discovery-ready"><CheckCircle2 size={18}/><p><strong>This process already has {job.approved_steps} approved steps.</strong> You can run the analysis with them now (no AI request), or design the steps again from this data below.</p>
      <button className="btn" disabled={busy} onClick={runOnly}>{running?<LoaderCircle size={16} className="spin"/>:<PlayCircle size={16}/>} {running||'Run the analysis with the approved steps'}</button></div>}
    <div className="discovery-setup">
      <section className="panel discovery-config">
        <div className="panel-head"><div><h3>1. Prepare business evidence</h3><p>All grouping and counts happen locally before any AI request.</p></div></div>
        <label className="field-label" htmlFor="discovery-context">Process definition and business context (optional)</label>
        <textarea id="discovery-context" className="discovery-context-textarea" rows={9} maxLength={3000}
          value={businessContext} onChange={e=>setBusinessContext(e.target.value)}
          placeholder={"Describe the process in detail. For example:\n• Scope: where it starts and where it ends.\n• Teams and systems involved.\n• Expected activities and decisions.\n• Common exceptions and rework.\n• Desired outcome."}
          aria-describedby="discovery-context-help"/>
        <div className="discovery-context-footer" id="discovery-context-help">
          <p className="input-help">Saved with the process documents. It is masked (names, e-mails, IDs, long numbers) and shown in the exact JSON preview before any AI call. Avoid confidential details.</p>
          <span className="discovery-context-count">{businessContext.length.toLocaleString()} / 3,000</span>
        </div>
        {cat&&<div className="discovery-note"><span>Work patterns found: <b>{fmt(cat.patterns)}</b> · {fmt(cat.hours,1)} h · the design request covers <b>{fmt(cat.design_request?.patterns)}</b> patterns ({pct(cat.design_request?.share_of_hours)} of the hours), about {fmt(cat.design_request?.approx_tokens)} tokens. Each pattern = application, masked screen and action; never rows, people or IDs.</span></div>}
        <button className="btn" onClick={prepare} disabled={busy||!job.process}>{busy&&!running?<LoaderCircle size={16} className="spin"/>:<Eye size={16}/>} Prepare exact JSON preview</button>
      </section>
      <section className="panel discovery-config">
        <div className="panel-head"><div><h3>2. Approve and generate</h3><p>Nothing is sent to the AI without explicit, named approval.</p></div></div>
        {design.task?<ApproveSend jobId={datasetId} kind="catalogue_design" req={design} ai={analysis.ai_status} icon={Sparkles} label="Generate business process map" onSend={generateDesign}
          consent="I reviewed the entire outgoing JSON, confirmed masking is sufficient, and am authorized to send it to the configured AI provider."/>
          :<div className="discovery-muted">Prepare and review evidence before enabling generation.</div>}
      </section>
    </div>
    {catLoading&&!cat&&<div className="stage-loading" role="status"><LoaderCircle className="spin" size={16}/> Loading the saved design, the work patterns and their hours… (large files take up to a minute the first time)</div>}
    {error&&<div className="discovery-error" role="alert">{error}</div>}
    {design.packages.length>0&&<section className="panel discovery-payload"><div className="panel-head"><div><h3>Review the exact evidence sent to the AI</h3><p>The preview is generated by the backend; no model request happens during preview.</p></div><button className="text-button" onClick={()=>downloadJson('ProcessLens_AI_Discovery_Request.json',design.packages[0].messages)}><ArrowDownToLine size={15}/> Save JSON</button></div>
      <div className="discovery-stats"><span><b>{fmt(cat?.design_request?.patterns)}</b> work patterns</span><span><b>{fmt(cat?.patterns)}</b> patterns found</span><span><b>{fmt(cat?.hours,2)}h</b> total local work</span><span><b>{pct(cat?.design_request?.share_of_hours)}</b> of hours in AI evidence</span></div>
      <div className="discovery-alert"><AlertTriangle size={18}/><p>Masking is rule-based and may miss confidential text, individual names or contextual identifiers. Inspect ALL text and do not send unauthorized client data. Patterns the AI does not see are linked locally to the closest approved step or kept as not linked; they are not silently discarded.</p></div>
      <ExactRequest req={design} className="json-preview discovery-json" label="" file="ProcessLens_AI_Discovery_Request.json"/>
    </section>}
    {cb&&<section className="panel discovery-result"><div className="panel-head"><div><h3>{cat?.design?.headline||'Proposed business stages and steps'}</h3><p>AI-proposed stages and steps. Review them, then approve by name: only approved steps are used, and every hour is measured from the original local data.</p></div><button className="text-button" onClick={()=>downloadJson('ProcessLens_AI_Discovered_Steps_INTERNAL.json',cb)}><ArrowDownToLine size={15}/> Internal JSON</button></div>
      <div className="discovery-note"><Sparkles size={16}/> <strong>AI hypothesis · SME validation required.</strong> {cb.stages.length} stages · {steps.length} steps{cat?.codebook_by?` · approved by ${cat.codebook_by}`:''}</div>
      <div className="discovery-step-grid">{steps.map(step=><div className="discovery-step-card" key={step.name}><b>{step.name}</b><p><strong>Stage:</strong> {step.stage}</p>{step.description&&<p><strong>What happens:</strong> {step.description}</p>}<small>Level 4 activities: {(step.activities||[]).map(a=>a.name).join(', ')||'—'}</small></div>)}</div>
      {!cat?.codebook_by?<div className="discovery-reviewed" style={{display:'flex',gap:10,alignItems:'center',flexWrap:'wrap'}}>
        <UserRound size={16}/><input value={by} onChange={e=>setBy(e.target.value)} placeholder="Your name" style={{maxWidth:260}}/>
        <button className="btn" disabled={busy||!by.trim()} onClick={approveSteps}><CheckCircle2 size={16}/> Approve these stages and steps</button></div>
      :<>
        <div className="panel-head" style={{marginTop:18}}><div><h3>3. Link every work pattern to a step</h3><p>The AI classifies the patterns the local rules could not link with confidence. Masked patterns only.</p></div></div>
        {(()=>{const pending=Boolean(cat?.classify_request?.requests)&&!cat?.classify  // something still to send: the request and its counts
        return <>
        {pending&&<div className="discovery-stats"><span><b>{fmt(cat.classify_request.patterns)}</b> patterns to classify</span><span><b>{fmt(cat.classify_request.requests)}</b> request(s)</span><span><b>{fmt(cat.classify_request.approx_tokens)}</b> tokens (largest request)</span>{cat.preview&&<span><b>{pct(cat.preview.not_linked_share)}</b> of hours not linked yet</span>}</div>}
        <div className={pending?'two-panels in-panel':'in-panel'}>{pending&&<div><ExactRequest req={classify} className="json-preview discovery-json" label="" file="ProcessLens_AI_Classify_Request.json"/></div>}
          <div>{classify.task&&!cat?.classify?<ApproveSend jobId={datasetId} kind="catalogue_classify" req={classify} ai={analysis.ai_status} icon={Sparkles} label="Classify the work patterns" onSend={generateClassify}
            consent="I reviewed the outgoing JSON and approve sending it to the configured AI provider."/>:cat?.classify?<div className="discovery-reviewed"><ShieldCheck size={17}/>Patterns classified by the AI.</div>
              :cat?.classify_request&&!cat.classify_request.requests?<div className="discovery-reviewed"><ShieldCheck size={17}/>Nothing left to classify: the approved design already links every work pattern. No AI request is needed.</div>:null}
            {cat?.preview&&<div className="table-wrap" style={{marginTop:12}}><table><thead><tr><th>Step</th><th>Hours</th><th>Share</th></tr></thead><tbody>{cat.preview.steps.map(s=><tr key={s.step}><td>{s.step}</td><td>{fmt(s.hours,2)}</td><td>{pct(s.share)}</td></tr>)}</tbody></table>
              <p className="input-help">Preview from the work catalogue. Its hours can differ a little from the final map, because the catalogue estimates the time of events without a recorded duration in its own way. The final map (after step 4) is the reference.</p></div>}
            <div className="panel-head" style={{marginTop:18}}><div><h3>4. Apply and run the analysis</h3><p>The approved steps become this process's steps; the analysis then runs locally (no AI).</p></div></div>
            <button className="btn" disabled={busy||!by.trim()} onClick={applyAndRun}>{running?<LoaderCircle size={16} className="spin"/>:<PlayCircle size={16}/>} {running||'Apply and build the process map'}</button>
          </div></div>
        </>})()}
      </>}
    </section>}
    {done&&map&&(nodes.length>0||level!=='step')&&<section className="panel discovery-result"><div className="panel-head"><div><h3>{job.process_name||'Business process map'}</h3><p>Approved business steps, with all node and application metrics calculated from the original local data.</p></div><button className="text-button" onClick={()=>downloadJson('ProcessLens_Business_Map_INTERNAL.json',map)}><ArrowDownToLine size={15}/> Internal JSON</button></div>
      <div className="discovery-stats"><span><b>{fmt(nodes.length)}</b> {levelNoun}{level==='activity'&&map?.step?` in “${map.step}”`:''}</span><span><b>{fmt(nodes.reduce((s,n)=>s+Number(n.hours||0),0),2)}h</b> linked app time</span><span><b>{pct(analysis.overview?.tracked_hours?nodes.reduce((s,n)=>s+Number(n.hours||0),0)/analysis.overview.tracked_hours:0)}</b> of all tracked hours linked to a step</span><span><b>{fmt(edges.length)}</b> observed movements</span></div>
      <div className="discovery-toolbar"><label>Level <select aria-label="Map level" value={level} onChange={e=>setLevel(e.target.value)}>{(map?.levels||[{value:'stage',label:'Level 2 · Stages'},{value:'step',label:'Level 3 · Steps'},{value:'activity',label:'Level 4 · Activities in a step'}]).map(l=><option key={l.value} value={l.value}>{l.label}</option>)}</select></label>
        {level==='activity'&&<label>Step <select aria-label="Step to open at Level 4" value={map?.step||lvStep} onChange={e=>setLvStep(e.target.value)}>{(map?.steps||stepOrder).map(x=><option key={x} value={x}>{x}</option>)}</select></label>}
        <label>Connections <select aria-label="AI map connection view" value={flowMode} onChange={e=>setFlowMode(e.target.value)}><option value="sequence">Business sequence (recommended)</option><option value="dominant">Dominant observed flow</option><option value="all">All observed transitions</option></select></label><label>Applications in nodes <select value={appLines} onChange={e=>setAppLines(Number(e.target.value))}><option value={4}>Top 4</option><option value={8}>Top 8</option><option value={9999}>All</option></select></label><label>Map orientation <select value={direction} onChange={e=>setDirection(e.target.value)}><option value="TB">Top to bottom</option><option value="LR">Left to right</option></select></label></div>
      {nodes.length===0?<div className="summary-note warning"><span>{level==='activity'?'No Level 4 activities were measured inside this step (its events carry no activity below the step).':'Nothing to show at this level yet.'}</span></div>:<FlowMap key={direction+appLines+flowMode+nodes.length+level+(map?.step||'')} nodes={nodes} edges={edges} kind="inferred" direction={direction} appLines={appLines} flowMode={flowMode} processContext="" sequenceOrder={order.filter(s=>ids.has(s))} nodeCoverage={100} pathCoverage={100}/>}
      <p className="chart-caption">{flowMode==='sequence'?'Business sequence is the approved order of the steps. Sequence arrows do not imply observed movements, and no transition frequency is invented. Switch to Dominant observed flow or All observed transitions to compare with recorded activity.':'The observed connections reflect participant-session movements between steps, which may include rework. Application hours are calculated across the full linked event dataset.'}</p>
    </section>}
    {done&&l4Step&&<section className="panel discovery-level4">
      <div className="panel-head"><div><h3>Inside the step · Level 4</h3><p>The activities within one approved step, measured locally from every event linked to it (applications, screen titles, clicks and the activity / task names of the file). The AI explanation below groups the same evidence into patterns and summarises it; it never changes the numbers.</p></div>
        <label className="field-inline">Step <select aria-label="Step for Level 4" value={l4Step} onChange={e=>{setLvStep(e.target.value)}}>{(map?.steps||stepOrder).map(x=><option key={x} value={x}>{x}</option>)}</select></label></div>
      {l4&&(l4.explanation?.report?.step_summary||l4.level4?.step_summary)&&<div className="l4-headline">
        <div className="l4-headline-label">{l4.explanation?.report?.step_summary?'This step in one sentence (AI, from the data below)':'This step in one sentence (from the data below)'}</div>
        <p className="stage-ai-headline">{l4.explanation?.report?.step_summary||l4.level4?.step_summary}</p>
        {(l4.explanation?.report?.summary_evidence||[]).length>0&&<div className="stage-evidence-list">
          {l4.explanation.report.summary_evidence.map((x,i)=><div className="stage-evidence-row" key={i}><span className="stage-evidence-num">{i+1}</span><div><strong>{x.point}</strong><small>{x.data}</small></div></div>)}
        </div>}
        <p className="input-help">The table below is the evidence: every activity inside the step, measured from the data.</p>
      </div>}
      {!l4?<div className="stage-loading"><LoaderCircle className="spin" size={16}/> Measuring the step…</div>
        :!(l4.level4?.activities||[]).length?<div className="summary-note warning"><span>{l4.level4?.note||'No Level 4 activity was measured inside this step.'}</span></div>
        :<div className="table-wrap"><table><thead><tr><th>Level 4 activity</th><th>Hours</th><th>Share of step</th><th>People</th><th>Main applications</th><th>Main screens</th><th>Summary (from the data)</th>{l4.explanation?.report?.level4_summaries?.length>0&&<th>AI summary</th>}</tr></thead><tbody>
          {l4.level4.activities.map(a=>{const ai=(l4.explanation?.report?.level4_summaries||[]).find(x=>x.activity===a.activity);return <tr key={a.activity}>
            <td><strong>{a.activity}</strong>{a.place&&<div className="input-help">{a.place}</div>}</td><td>{fmt(a.hours,2)}</td><td>{pct(a.share)}</td><td>{fmt(a.people)}</td>
            <td>{(a.apps||[]).map(x=>x.app).join(', ')}</td><td title={(a.screens||[]).join(' | ')}>{(a.screens||[]).slice(0,2).join(', ')}</td><td>{a.summary}</td>
            {l4.explanation?.report?.level4_summaries?.length>0&&<td>{ai?.summary||'—'}</td>}</tr>})}
        </tbody></table></div>}
      <StageInsightPanel key={datasetId+':'+l4Step} datasetId={datasetId} stage={l4Step} granularity="Level 3 step" applications={l4Apps} activities={[]} aiReady={Boolean(analysis.ai_status?.available)} aiReason={analysis.ai_status?.reason} aiStatus={analysis.ai_status} onExplained={()=>api.stepPanel(datasetId,l4Step).then(setL4).catch(()=>{})}/>
    </section>}
  </div>
}
