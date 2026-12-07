import React, {useEffect, useMemo, useState} from 'react'
import {ArrowDownToLine, CheckCircle2, FileText, Info, ShieldCheck} from 'lucide-react'
import {Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis} from 'recharts'
import {api} from '../api.js'

const colors = {blue:'#155eef', sky:'#86adec', slate:'#bdc9da'}
const fmt = (v, n=0) => Number(v||0).toLocaleString(undefined,{maximumFractionDigits:n,minimumFractionDigits:n})
const typeColor = {Process:colors.blue,'Non-process':colors.sky,Unclassified:colors.slate}
const chartStyle = {background:'#fff',border:'1px solid #dce7f7',borderRadius:9,fontSize:12}
const ChartBox = ({children,height=190}) => <div style={{height,width:'100%'}}><ResponsiveContainer width="100%" height="100%">{children}</ResponsiveContainer></div>

function SmallBars({rows,valueKey,labelKey}) {
  const max=Math.max(1,...rows.map(r=>Number(r[valueKey]||0)))
  return <div className="br-bars">{rows.slice(0,6).map((r,i)=><div key={i} className="br-bar-row">
    <div className="br-bar-label"><span>{r[labelKey]}</span><b>{fmt(r[valueKey],valueKey==='hours'?1:0)}{valueKey==='hours'?'h':''}</b></div>
    <div className="br-track"><div style={{width:`${100*Number(r[valueKey]||0)/max}%`}}/></div>
  </div>)}</div>
}

export default function BusinessReadout({analysis, meta, aiReport}) {
  const [includeAI,setIncludeAI]=useState(false)
  const [reviewed,setReviewed]=useState(false)
  const [exporting,setExporting]=useState(false)
  const [error,setError]=useState('')
  const snapshot=analysis?.stakeholder?.snapshot
  const ideas=analysis?.stakeholder?.candidates||[]
  useEffect(()=>{setReviewed(false);setIncludeAI(false);setError('')},[analysis?.ai?.fingerprint])
  useEffect(()=>{if(!aiReport)setIncludeAI(false)},[aiReport])
  const daily=snapshot?.daily_participants||[]
  const typ=snapshot?.app_types||[]
  const topApps=useMemo(()=>[...(snapshot?.app_classes||[])].sort((a,b)=>b.hours-a.hours).slice(0,6),[snapshot])
  const cats=useMemo(()=>Object.entries((snapshot?.title_categories||[]).reduce((acc,row)=>{
    acc[row.label]=(acc[row.label]||0)+Number(row.events||0);return acc
  },{})).map(([label,events])=>({label,events})).sort((a,b)=>b.events-a.events).slice(0,5),[snapshot])
  const caseFlow=snapshot?.case_flow||{}
  const nodes=Object.fromEntries((caseFlow.nodes||[]).map(x=>[x.id,x.semantic_hint||'Unclassified stage']))
  const topEdges=[...(caseFlow.edges||[])].sort((a,b)=>b.transitions-a.transitions).slice(0,3)
  if(!snapshot)return null
  const o=snapshot.overview
  async function exportPdf(){
    setError('');setExporting(true)
    try{
      window.open('/api/jobs/'+encodeURIComponent(meta.dataset_id)+'/stakeholder.html','_blank','noopener')
    }catch(err){setError(err.message)}finally{setExporting(false)}
  }
  return <section className="br-readout" aria-label="Business stakeholder readout">
    <div className="br-head">
      <div><div className="br-kicker">BUSINESS STAKEHOLDER READOUT</div>
        <h2>Evidence-led process intelligence</h2>
        <p>A chart-first overview built from the analyzed event data. Recommendations are opportunities to validate, not guaranteed benefits.</p>
      </div><span className="br-label"><ShieldCheck size={15}/> Aggregate only</span>
    </div>
    <div className="br-scope-title">SCOPE OF ANALYSIS</div>
    <div className="br-kpis">
      {[
        ['Participants',fmt(o.participants)],
        ['Days',fmt(o.days)],
        ['Total processing time',o.process_classification_available?`${fmt(o.process_hours,1)}h`:'N/A'],
        ['Cases',fmt(o.cases)],
        ['Process applications',o.process_classification_available?fmt(o.process_applications):'N/A'],
      ].map(([label,value])=><div key={label}><strong>{value}</strong><span>{label}</span></div>)}
    </div>
    <p className="br-kpi-foot">{o.first_date} to {o.last_date} · Process hours depend on source classification and selected duration method. Case and flow metrics use case-linked events only.</p>
    <div className="br-grid">
      <div className="br-tile"><h3>Daily participant trend</h3><p>Distinct participants with activity by observed date</p>
        <ChartBox><LineChart data={daily} margin={{top:12,right:14,left:-26,bottom:2}}><CartesianGrid vertical={false} stroke="#e7edf6"/><XAxis dataKey="date" tick={{fontSize:10}} tickFormatter={v=>String(v).slice(5)} minTickGap={14}/><YAxis allowDecimals={false} tick={{fontSize:10}}/><Tooltip contentStyle={chartStyle}/><Line type="monotone" dataKey="participants" dot={false} stroke={colors.blue} strokeWidth={2.5}/></LineChart></ChartBox>
      </div>
      <div className="br-tile"><h3>Process vs non-process time</h3><p>Tracked hours by source application classification</p>
        <ChartBox><PieChart><Pie data={typ} dataKey="hours" nameKey="type" innerRadius={48} outerRadius={73} cx="50%" cy="49%" paddingAngle={3}>{typ.map((x,i)=><Cell key={i} fill={typeColor[x.type]||colors.slate}/>)}</Pie><Tooltip formatter={v=>`${fmt(v,2)}h`} contentStyle={chartStyle}/></PieChart></ChartBox>
        <div className="br-legend">{typ.map(x=><span key={x.type}><i style={{background:typeColor[x.type]||colors.slate}}/>{x.type}: {fmt(x.hours,1)}h</span>)}</div>
      </div>
      <div className="br-tile"><h3>Where tracked time concentrates</h3><p>Generic application groups (not raw system names)</p><SmallBars rows={topApps} labelKey="label" valueKey="hours"/></div>
      <div className="br-tile"><h3>What recorded activity resembles</h3><p>Keyword-based title categories; classification requires validation</p><SmallBars rows={cats} labelKey="label" valueKey="events"/></div>
    </div>
    <div className="br-flow-section">
      <div className="br-flow-title"><div><h3>Observed case transitions</h3><p>Top direct-follows stage changes. No-case navigation is not a transaction flow.</p></div><span className="br-pill">{fmt(caseFlow?.case_metrics?.count)} cases</span></div>
      {topEdges.length>0?<div className="br-transitions">{topEdges.map((edge,i)=><div key={i} className="br-edge">
        <span>{nodes[edge.source]||'Generic stage'}</span><b aria-label="leads to">→</b><span>{nodes[edge.target]||'Generic stage'}</span><strong>{fmt(edge.transitions)} transitions</strong>
      </div>)}</div>:<div className="br-empty">No case-linked transitions; do not treat navigation sessions as proven business cases.</div>}
    </div>
    <div className="br-opportunities"><div className="br-flow-title"><div><h3>Recommended investigation areas</h3><p>Priorities must be agreed with the process owner after reviewing sample cases and exceptions.</p></div><span className="br-pill">{aiReport?'AI readout available':'Local evidence'}</span></div>
      <div className="br-candidate-grid">{ideas.map((rec,i)=><article key={i} className="br-candidate"><div className="br-candidate-no">0{i+1} / INVESTIGATE</div><h4>{rec.title}</h4><p className="br-observed"><b>Observed context</b>{rec.evidence}</p><p><b>Action to evaluate</b>{rec.approach}</p><p><b>Validation gate</b>{rec.gate}</p></article>)}</div>
    </div>
    <div className="br-export"><div className="br-export-title"><FileText size={23}/><div><h3>Business stakeholder PDF · 4 visual pages (5 with AI)</h3><p>Executive snapshot · application footprint · observed process paths · recommendations and next steps</p></div></div>
      {aiReport&&<label className="br-check"><input type="checkbox" checked={includeAI} onChange={e=>{setIncludeAI(e.target.checked);setReviewed(false)}}/> Include generated AI hypotheses (clearly labeled, not verified facts)</label>}
      <label className="br-check"><input type="checkbox" checked={reviewed} onChange={e=>setReviewed(e.target.checked)}/> I reviewed the summary and confirmed it is appropriate to share with the intended stakeholders.</label>
      <div className="br-export-bottom"><p><Info size={14}/> No raw titles, participant/case IDs, API keys, or source application names are included. AI suggestions remain subject to SME validation.</p>
        <button className="btn" disabled={!reviewed||exporting} onClick={exportPdf}><ArrowDownToLine size={16}/> {exporting?'Generating PDF…':'Export stakeholder PDF'}</button></div>
      {error&&<div className="br-export-error" role="alert">{error}</div>}
    </div>
  </section>
}
