import React, {useMemo, useState} from 'react'
import {ArrowDownToLine, BookOpen, CheckCircle2, ChevronRight, ShieldCheck, Workflow} from 'lucide-react'
import {ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, LineChart, Line, CartesianGrid} from 'recharts'
import {api,downloadJson} from '../api.js'
const fmt=(n,d=0)=>Number(n||0).toLocaleString(undefined,{maximumFractionDigits:d,minimumFractionDigits:d})
function M({label,value}){return <div className="tr-metric"><b>{value}</b><span>{label}</span></div>}
function H({index,title,subtitle}){return <div className="tr-slide-title"><span>{String(index).padStart(2,'0')} / 07</span><div><h3>{title}</h3><p>{subtitle}</p></div></div>}
function Bars({rows}){
 const max=Math.max(1,...rows.map(x=>Number(x.hours||0)))
 return <div className="tr-bars">{rows.map((x,i)=><div key={i} className="tr-bar"><div><span>{x.label}</span><b>{fmt(x.hours,1)}h</b></div><div className="tr-track"><i style={{width:`${100*Number(x.hours||0)/max}%`}}/></div></div>)}</div>
}
function Fact({code,evidence}){
 const item=evidence?.find(x=>x.id===code)
 return <div className="tr-evidence"><b>{code||'Evidence'}</b>{item?.observed_fact||'Evidence requires validation.'}</div>
}
const chartStyle={fontSize:11,background:'#fff',border:'1px solid #dce7f7',borderRadius:8}
const APP_SCOPES=[['process','Process applications'],['non','Non-process applications'],['all','All applications']]
function AppMix({apps,classified}){
 // the real application names (as on Data Insights), process and non-process apart; a filter on screen
 const [scope,setScope]=useState(classified?'process':'all')
 const rows=(apps||[]).filter(a=>scope==='all'||!classified||(scope==='process'?a.app_type==='Process':a.app_type!=='Process'))
 const merged=Object.values(rows.reduce((m,a)=>{const k=a.application;m[k]=m[k]||{label:k,hours:0};m[k].hours+=Number(a.hours||0);return m},{})).sort((a,b)=>b.hours-a.hours).slice(0,8)
 const total=rows.reduce((t,a)=>t+Number(a.hours||0),0)
 return <div className="tr-chart-block">
  <div className="tr-chart-head"><h4>Time by application</h4>{classified&&<div className="tr-filter" role="group" aria-label="Applications shown">{APP_SCOPES.map(([k,l])=><button key={k} type="button" className={scope===k?'on':''} onClick={()=>setScope(k)}>{l}</button>)}</div>}</div>
  <p className="tr-note tight">{fmt(total,1)} h in {APP_SCOPES.find(x=>x[0]===scope)[1].toLowerCase()}{classified?'':' (the work is not classified into process and non-process)'}</p>
  {merged.length?<Bars rows={merged}/>:<p className="tr-note">No applications in this group.</p>}
 </div>
}
function StepHours({visuals,limit=8}){
 // as many rows as the application chart beside it, so neither column leaves a gap; the rest on request
 const [all,setAll]=useState(false)
 const sorted=[...(visuals?.steps||[])].sort((a,b)=>b.hours-a.hours)
 const steps=all?sorted:sorted.slice(0,limit)
 const total=(visuals?.steps||[]).reduce((t,x)=>t+Number(x.hours||0),0)
 return <div className="tr-chart-block">
  <div className="tr-chart-head"><h4>Where the process time goes · Level 3 steps</h4></div>
  <p className="tr-note tight">{steps.length?`${fmt(total,1)} h of process work · ${visuals.basis}`:(visuals?.basis||'No steps measured yet.')}</p>
  {steps.length>0&&<Bars rows={steps.map(x=>({label:x.step+(x.cases?` · ${fmt(x.cases)} cases`:''),hours:x.hours}))}/>}
  {sorted.length>limit&&<button type="button" className="tr-more" onClick={()=>setAll(x=>!x)}>{all?'Show the top '+limit+' steps':`Show all ${sorted.length} steps`}</button>}
 </div>
}
export function AsIsMap({visuals}){
 const stages=visuals?.stages||[]
 if(!stages.length)return <p className="tr-note">{visuals?.basis||'Build the process map on the Process Map page first.'}</p>
 let n=0
 return <div className="tr-asis">
  <div className="tr-lanes">{stages.map((st,i)=><React.Fragment key={st.name+i}>
   {i>0&&<div className="tr-lane-arrow" aria-hidden="true"><ChevronRight size={18}/></div>}
   <div className={'tr-lane'+(stages.length===1?' solo':'')}><div className="tr-lane-head"><b>{st.name}</b><span>{fmt(st.hours,1)} h</span></div>
    <div className="tr-lane-steps">{st.steps.map(x=>{n+=1;return <div className="tr-lane-step" key={x.step+n}><i>{n}</i><div><strong>{x.step}</strong><small>{fmt(x.hours,1)} h{x.cases?` · ${fmt(x.cases)} cases`:''}{x.people?` · ${fmt(x.people)} people`:''}</small></div></div>})}</div>
   </div></React.Fragment>)}</div>
  {(visuals.edges||[]).length>0&&<div className="tr-handoffs"><h4>Most frequent hand-offs between steps</h4>
   {visuals.edges.slice(0,8).map((e,i)=><div className="tr-handoff" key={i}><span>{e.from}</span><ChevronRight size={14}/><span>{e.to}</span><b>{fmt(e.count)}×</b></div>)}</div>}
  <p className="tr-note tight">Steps in the {visuals.order_source||'approved order'} as on the Process Map page; hours are measured locally.</p>
 </div>
}
export default function TransformationReadout({analysis,meta,report}){
 const visuals=analysis.readout_visuals
 const classified=Boolean(analysis.overview?.process_classification_available)
 const [reviewed,setReviewed]=useState(false),[includeLabels,setIncludeLabels]=useState(false),[confirmedLabels,setConfirmedLabels]=useState(false),[exporting,setExporting]=useState(false),[error,setError]=useState('')
 const context=analysis.ai.transformation
 const snapshot=analysis.stakeholder.snapshot
 const e=context.payload.evidence_catalog||[]
 const overview=snapshot.overview
 async function exportPdf(){
   setError('');setExporting(true)
   try {api.readoutPdf(meta.dataset_id)}
   catch(err){setError(err.message)}finally{setExporting(false)}
 }
 return <div className="tr-report">
  <div className="tr-topline"><span><BookOpen size={17}/> Seven-section business transformation readout</span><span><ShieldCheck size={15}/> Aggregated evidence + AI hypotheses</span></div>
  <div className="tr-cover">
   <H index={1} title="Business transformation" subtitle="Executive objective and validated data scope"/>
   <h2>{report?.headline||'Evidence-led operations transformation'}</h2>
   <p>{report?.transformation_objective||'Generate the AI readout to turn the observed process evidence into a proposed business transformation storyline.'}</p>
   <div className="tr-kpi-title">SCOPE OF ANALYSIS</div>
   <div className="tr-kpis"><M label="Participants" value={fmt(overview.participants)}/><M label="Observed days" value={fmt(overview.days)}/><M label="Process hours" value={overview.process_classification_available?fmt(overview.process_hours,1):'N/A'}/><M label="Observed case IDs" value={fmt(overview.cases)}/><M label="Process apps" value={overview.process_classification_available?fmt(overview.process_applications):'N/A'}/></div>
   <p className="tr-note">{overview.first_date} to {overview.last_date} · Tracked durations and case completeness need validation.</p>
  </div>
  <div className="tr-visual-grid">
   <section className="tr-section tr-wide"><H index={2} title="Where work is concentrated" subtitle="Real application names and the Level 3 steps, measured locally; findings by the AI"/>
    <div className="tr-two"><AppMix apps={analysis.applications?.by_app} classified={classified}/><StepHours visuals={visuals}/></div>
    {(report?.findings||[]).length>0&&<div className="tr-claims">{report.findings.slice(0,4).map((f,i)=><div className="tr-claim" key={i}><strong>{f.headline}</strong><p>{f.interpretation}</p><Fact code={f.evidence_id} evidence={e}/></div>)}</div>}
   </section>
   <section className="tr-section tr-wide"><H index={3} title="The As-Is process" subtitle="The business process map of the Process Map page: stages, their steps in order and the main hand-offs"/>
    <AsIsMap visuals={visuals}/>
   </section>
   <section className="tr-section tr-wide"><H index={4} title="Effort and handoffs" subtitle="Risk and friction hypotheses requiring confirmation"/>
    <div className="tr-mini-metrics"><M label="App switches" value={fmt(snapshot.operational_signals.application_switches)}/><M label="Revisiting cases" value={overview.cases?`${fmt(snapshot.case_flow?.case_metrics?.cases_with_revisits_pct,1)}%`:'N/A'}/></div>
    <div className="tr-claims">{(report?.risks||[]).map((item,i)=><div className="tr-claim" key={i}><strong>{item.headline}</strong><p>{item.interpretation}</p><Fact code={item.evidence_id} evidence={e}/></div>)}</div>
   </section>
   <section className="tr-section"><H index={5} title="Targeted interventions" subtitle="Problem hypothesis, proposed fix, testable KPI and decision gate"/>
    <div className="tr-portfolio">{(report?.interventions||[]).map((item,i)=><article className="tr-intervention" key={i}><small>0{i+1} / {item.priority}</small><h4>{item.title}</h4><Fact code={item.evidence_id} evidence={e}/><p><b>Proposed change</b>{item.proposed_change}</p><p><b>Test KPI</b>{item.kpi_to_test}</p><p><b>Validate</b>{item.validation_gate}</p></article>)}</div>
   </section>
   <section className="tr-section"><H index={6} title="To-Be: agent-driven workflow" subtitle="Conditional model with human oversight of business decisions"/>
    <div className="tr-orch">ORCHESTRATOR <p>{report?.orchestrator_role||'Generate the AI readout to see proposed agent responsibilities.'}</p></div>
    <div className="tr-agent-grid">{(report?.agents||[]).map((a,i)=><article key={i}><h4>{a.title}</h4><p>{a.role}</p>{(a.actions||[]).map((x,j)=><div key={j} className="tr-agent-action">{j+1}. {x}</div>)}<small>Human control: {a.human_control}</small></article>)}</div>
   </section>
   <section className="tr-section"><H index={7} title="Outcomes and scale path" subtitle="Prove the result in a pilot before making benefit claims"/>
    <div className="tr-agent-grid">{(report?.outcomes||[]).map((o,i)=><article key={i}><h4>{o.title}</h4><p>{o.target_direction}</p><b>Primary KPI: {o.kpi}</b><p>How proven: {o.how_to_measure}</p><small>Scale gate: {o.scale_gate}</small></article>)}</div>
    <div className="tr-decisions">{(report?.decisions||[]).map((x,i)=><div key={i}><b>Decision {i+1}</b>{x}</div>)}</div>
   </section>
  </div>
  <div className="tr-export"><div><h3>Export the seven-section readout (PDF or HTML)</h3><p>{report?'Ready for stakeholder review. The PDF and the HTML page show every chart (process and non-process applications, Level 3 steps and the process map) without filters. Numbers come from the local analysis; proposed actions are AI hypotheses.':'Generate the AI transformation narrative first. PDF export becomes available when the report is complete.'}</p></div>
   {report&&<div className="tr-actions">
    <label><input type="checkbox" checked={includeLabels} onChange={evt=>{setIncludeLabels(evt.target.checked);setConfirmedLabels(false);setReviewed(false)}}/> Include actual mapped process-stage names in the exported PDF (internal sharing only; never sent to the AI).</label>
    {includeLabels&&<label><input type="checkbox" checked={confirmedLabels} onChange={evt=>setConfirmedLabels(evt.target.checked)}/> I confirm that the source hierarchy labels have been checked for confidential information and are approved for these recipients.</label>}
    <label><input type="checkbox" checked={reviewed} onChange={evt=>setReviewed(evt.target.checked)}/> I have reviewed the data, proposed recommendations and sharing authorization.</label>
    <button type="button" className="btn" disabled={!reviewed||exporting||(includeLabels&&!confirmedLabels)} onClick={exportPdf}><ArrowDownToLine size={16}/>{exporting?'Rendering PDF...':'Export seven-page PDF'}</button>
    <button type="button" className="btn secondary" disabled={!reviewed} onClick={()=>api.readoutHtml(meta.dataset_id)}><ArrowDownToLine size={16}/>Export HTML page</button>
    <button type="button" className="text-button" onClick={()=>downloadJson('ProcessLens_Transformation_Readout.json',report)}>Download structured JSON</button>
   </div>}{error&&<div role="alert" className="br-export-error">{error}</div>}
  </div>
 </div>
}
