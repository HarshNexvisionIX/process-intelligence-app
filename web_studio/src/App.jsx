import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  Activity, ArrowDownToLine, ArrowRight, BarChart3, BookOpen, BrainCircuit, CalendarDays, FolderOpen, Plus,
  CheckCircle2, ChevronDown, CircleAlert, ClipboardCopy, Database, FileUp,
  Filter, GitBranch, Grid2X2, HardDrive, Info, KeyRound, LayoutDashboard,
  Link2, LoaderCircle, LockKeyhole, RefreshCcw, Search, Settings2, ShieldCheck,
  Sparkles, Users, Workflow, X, Zap
} from 'lucide-react'
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart,
  Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis
} from 'recharts'
import FlowMap from './components/FlowMap.jsx'
import AIDiscoveryPage from './components/AIDiscoveryPage.jsx'
import StageInsightPanel from './components/StageInsightPanel.jsx'
import { useExactRequest, ExactRequest, ApproveSend, ProviderStatus, NotReady } from './components/StudioAI.jsx'
import BusinessReadout from './components/BusinessReadout.jsx'
import TransformationReadout from './components/TransformationReadout.jsx'
import ProcessLibrary from './components/ProcessLibrary.jsx'
import './styles/transformation.css'
import { api, downloadCsv, downloadJson } from './api.js'
import { graphIdentity, mapViewField, mapViewOptions, mapSelectionWarning } from './processMapOptions.js'

const colors = { primary: '#155eef', secondary: '#78a5ed', ink: '#182f50', sky: '#a6c7ff', gray: '#c3d0e3', blue: '#417ee8' }
const typeColors = { Process: colors.primary, 'Non-process': colors.secondary, Unclassified: colors.gray }
const schemaFields = [
  ['timestamp', 'Event timestamp *'], ['participant', 'Participant / user *'], ['application', 'Application name *'], ['activity', 'Activity alias *'],
  ['title', 'Screen / window title'], ['case_id', 'Case ID'], ['level1', 'Level 1 process'], ['level2', 'Level 2 process'],
  ['level3', 'Level 3 process'], ['duration', 'Activity duration'], ['end_timestamp', 'End timestamp'],
  ['process_flag', 'Process / non-process flag'], ['device', 'Device ID']
]
const sidebar = [
  ['insights', BarChart3, 'Data Insights'],
  ['process', Workflow, 'Process Map'],
  ['ai', BrainCircuit, 'AI Analyst'],
  ['settings', Settings2, 'Data & Settings'],
  ['library', BookOpen, 'Process library'],
]
const PAGES = new Set(sidebar.map(x => x[0]))
function fmt(n, digits=0) { return Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits }) }
function shortDate(s) { if (!s) return '—'; const d = new Date(s + 'T00:00:00'); return Number.isNaN(d.valueOf()) ? s : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) }
function pivot(rows, xkey='date', dimension='app_type', value='hours') {
  const by = new Map()
  for (const r of rows || []) { const k = String(r[xkey]); const cell = by.get(k) || {[xkey]: k}; cell[r[dimension]] = (cell[r[dimension]] || 0) + Number(r[value] || 0); by.set(k, cell) }
  return Array.from(by.values()).sort((a,b) => String(a[xkey]).localeCompare(String(b[xkey])))
}
const tooltipStyle = { background: '#fff', border: '1px solid #dce7f7', borderRadius: 9, boxShadow: '0 8px 30px #153f7417', color:'#28486c', fontSize: 12 }
function ChartWrap({children, height=280}) { return <div style={{height, width:'100%'}}><ResponsiveContainer width="100%" height="100%">{children}</ResponsiveContainer></div> }
function Panel({title, subtitle, action, children, className=''}) {
  return <section className={'panel '+className}><div className="panel-head"><div><h3>{title}</h3>{subtitle && <p>{subtitle}</p>}</div>{action}</div>{children}</section>
}
function Metric({label, value, icon: Icon, foot, tint='aqua'}) {
  return <div className="metric"><div className={'metric-icon '+tint}><Icon size={19}/></div><div className="metric-label">{label}</div><div className="metric-value">{value}</div>{foot && <div className="metric-foot">{foot}</div>}</div>
}
function Tag({children, tone='neutral'}) { return <span className={'tag '+tone}>{children}</span> }
function Empty({children}) { return <div className="no-data"><Database size={29}/><p>{children || 'No data available for this view.'}</p></div> }
function DataTable({rows=[], columns=[], max=25, empty='No records', onExport}) {
  if (!rows?.length) return <Empty>{empty}</Empty>
  return <div className="table-wrap"><table><thead><tr>{columns.map(c => <th key={c.key}>{c.label}</th>)}</tr></thead><tbody>
    {rows.slice(0, max).map((row,i) => <tr key={i}>{columns.map(c => <td key={c.key}>{c.render ? c.render(row[c.key],row) : typeof row[c.key] === 'number' ? fmt(row[c.key], c.digits ?? (Number.isInteger(row[c.key]) ? 0 : 2)) : String(row[c.key] ?? '—')}</td>)}</tr>)}</tbody></table>
    {(rows.length > max || onExport) && <div className="table-footer"><span>Showing {Math.min(max,rows.length)} of {fmt(rows.length)} rows</span>{onExport && <button className="text-button" onClick={onExport}><ArrowDownToLine size={14}/> Export CSV</button>}</div>}
  </div>
}
function HorizontalBars({rows=[], nameKey, valueKey, max=8, suffix='', color=colors.primary, format}) {
  const data = (rows || []).slice(0,max)
  if (!data.length) return <Empty/>
  const biggest = Math.max(1,...data.map(row => Number(row[valueKey] || 0)))
  return <div className="horizontal-bars">{data.map((item,i) => <div className="bar-line" key={i}>
    <div className="bar-label-row"><span title={String(item[nameKey])}>{String(item[nameKey]).length>45 ? String(item[nameKey]).slice(0,42)+'…' : item[nameKey]}</span><strong>{format ? format(item[valueKey]) : fmt(item[valueKey], Number.isInteger(item[valueKey]) ? 0 : 1)}{suffix}</strong></div>
    <div className="bar-track"><div className="bar-fill" style={{ width: `${Math.max(.5, 100 * Number(item[valueKey] || 0)/biggest)}%`, background: color }}/></div>
  </div>)}</div>
}
function SummaryNote({children, warn=false}) { return <div className={'summary-note '+(warn?'warning':'')}><Info size={16}/><span>{children}</span></div> }
function StatusBanner({type='error',children,onClose}) { return <div className={'status-banner '+type}><CircleAlert size={17}/><span>{children}</span>{onClose && <button onClick={onClose}><X size={16}/></button>}</div> }
function Button({children,onClick,variant='',disabled=false,loading=false,type='button'}) { return <button className={'btn '+variant} type={type} onClick={onClick} disabled={disabled||loading}>{loading?<LoaderCircle size={17} className="spin"/>:null}{children}</button> }
function SectionHeader({eyebrow, title, subtitle}) { return <div className="section-intro"><div className="eyebrow">{eyebrow}</div><h2>{title}</h2><p>{subtitle}</p></div> }
function buildOptions(meta) {
  return {dataset_id: meta.dataset_id, mapping: meta.suggested_mapping, duration_unit:'seconds', duration_cap_seconds:300,
    use_process_flag: Boolean(meta.suggested_mapping.process_flag), process_apps:[], min_active_days:5,
    case_granularity:'level2', navigation_view:'heuristic business stage', session_gap_minutes:30, organization_terms:[],
    business:{process_name:'', by:'', no_documents_reason:''}}
}
function ScopeKpis({overview:o,quality={},heading='Scope of analysis'}) {
  const processAvailable=Boolean(o.process_classification_available)
  const items=[
    ['Participants',fmt(o.participants)],
    ['Days in scope',fmt(o.days)],
    ['Process time',processAvailable?`${fmt(o.process_hours,1)} h`:'N/A'],
    ['Observed cases',fmt(o.cases)],
    ['Process applications',processAvailable?fmt(o.process_applications):'N/A'],
  ]
  return <section className="scope-strip" aria-label={heading}>
    <div className="scope-strip-heading">{heading}</div>
    <div className="scope-strip-grid">{items.map(([label,value])=><div className="scope-strip-cell" key={label}><strong>{value}</strong><span>{label}</span></div>)}</div>
    <div className="scope-strip-foot">{o.first_date} to {o.last_date} · {fmt(o.events)} valid events · {quality.duration_hours_are_estimated?'Time inferred from bounded event gaps':'Time from supplied duration/end timestamps'} · Cases and paths reflect only case-linked records.</div>
  </section>
}
function OverviewPage({r, onNav}) {
  const {overview:o, quality:q, participation:p, applications:a, case:ca} = r
  const apps = (a.by_app || []).filter(x => x.app_type !== 'Unclassified').slice(0,8)
  const t = a.type_summary || []
  const dateLabel = `${shortDate(o.first_date)} — ${shortDate(o.last_date)}, ${String(o.last_date||'').slice(0,4)}`
  return <>
    <SectionHeader eyebrow="PERFORMANCE SNAPSHOT" title="Process intelligence overview" subtitle="Understand your event footprint, participation and application usage at a glance."/>
    <div className="metrics-grid">
      <Metric label="Events analyzed" value={fmt(o.events)} icon={Activity} foot="Valid timestamp events"/>
      <Metric label="Participants" value={fmt(o.participants)} icon={Users} foot={`${p.regular_count} regular · ${p.occasional_count} occasional`} tint="blue"/>
      <Metric label="Tracked hours" value={`${fmt(o.tracked_hours,1)}h`} icon={CalendarDays} foot={q.duration_hours_are_estimated ? 'Estimated from event gaps' : 'From event durations'} tint="orange"/>
      <Metric label="Case coverage" value={`${fmt(o.case_event_coverage_pct,1)}%`} icon={GitBranch} foot={`${fmt(o.cases)} distinct cases`} tint="violet"/>
    </div>
    <div className="info-strip"><span><CalendarDays size={16}/> <strong>Observation window</strong> {dateLabel}</span><span><HardDrive size={16}/> <strong>Devices</strong> {fmt(o.devices)}</span><span><Database size={16}/> <strong>Days spanned</strong> {fmt(o.days)}</span><button onClick={()=>onNav('settings')}>View configuration <ArrowRight size={14}/></button></div>
    <div className="two-panels wide-left">
      <Panel title="Daily workforce participation" subtitle="Unique participants per day across the observed period" action={<button className="text-button" onClick={()=>onNav('participants')}>Explore <ArrowRight size={15}/></button>}>
        <ChartWrap><AreaChart data={p.daily} margin={{top:12,right:15,left:-26,bottom:0}}><defs><linearGradient id="workers" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#155eef" stopOpacity={.28}/><stop offset="100%" stopColor="#155eef" stopOpacity={0}/></linearGradient></defs><CartesianGrid vertical={false} stroke="#e5ecf7"/><XAxis dataKey="date" tickFormatter={shortDate} tick={{fontSize:11}} minTickGap={20}/><YAxis allowDecimals={false} tick={{fontSize:11}}/><Tooltip contentStyle={tooltipStyle}/><Area type="monotone" dataKey="participants" name="Participants" stroke={colors.primary} fill="url(#workers)" strokeWidth={2.5}/></AreaChart></ChartWrap>
      </Panel>
      <Panel title="Time by application type" subtitle="Process vs non-process usage share">
        <ChartWrap height={245}><PieChart><Pie data={t} dataKey="hours" nameKey="app_type" cx="50%" cy="50%" innerRadius={68} outerRadius={94} paddingAngle={3}>{t.map((entry,i)=><Cell key={i} fill={typeColors[entry.app_type]||colors.gray}/>)}</Pie><Tooltip contentStyle={tooltipStyle} formatter={v=>`${fmt(v,2)} h`}/></PieChart></ChartWrap>
        <div className="legend-inline">{t.map(x=><span key={x.app_type}><i style={{background:typeColors[x.app_type]||colors.gray}}/>{x.app_type} <b>{fmt(x.hours,1)}h</b></span>)}</div>
      </Panel>
    </div>
    <div className="two-panels">
      <Panel title="Most-used process applications" subtitle="Ranked by tracked time" action={<button className="text-button" onClick={()=>onNav('applications')}>All applications <ArrowRight size={14}/></button>}>
        <HorizontalBars rows={a.by_app.filter(x=>x.app_type==='Process').slice(0,6)} nameKey="application" valueKey="hours" suffix="h" color={colors.primary}/>
      </Panel>
      <Panel title="Frequent case steps" subtitle="Observed process activities when case IDs are available" action={<button className="text-button" onClick={()=>onNav('process')}>Open process map <ArrowRight size={14}/></button>}>
        <HorizontalBars rows={ca.nodes.slice(0,6)} nameKey="stage" valueKey="events" color={colors.blue}/>
        {!ca.nodes.length && <SummaryNote>No case IDs in this dataset. You can use the navigation-based discovery instead.</SummaryNote>}
      </Panel>
    </div>
    <Panel title="Data-quality checks" subtitle="Key assumptions and coverage counts to review before interpreting any process metrics">
      <div className="data-quality-grid"><div><span>Source event rows</span><strong>{fmt(q.source_rows)}</strong></div><div><span>Valid timestamp events</span><strong>{fmt(q.valid_timestamp_rows)}</strong></div><div><span>Invalid timestamp rows dropped</span><strong>{fmt(q.invalid_timestamp_rows_dropped)}</strong></div><div><span>Unclassified application events</span><strong>{fmt(q.unclassified_app_events)}</strong></div><div><span>Negative durations replaced</span><strong>{fmt(q.negative_durations_replaced_with_zero)}</strong></div><div><span>Duration convention</span><strong>{q.duration_method}</strong></div></div>
    </Panel>
    {q.duration_hours_are_estimated && <SummaryNote warn>Duration values are inferred from participant-to-participant event gaps (capped), not measured active work. Avoid presenting these hours as exact productive time.</SummaryNote>}
  </>
}
function ParticipantsPage({r}) {
  const p=r.participation, active=p.coverage||[]
  const dates = Array.from(new Set(p.daily.map(x=>x.date))).slice(-30)
  const subset = active.slice(0,13)
  const lookup = new Set(p.attendance.map(x=>String(x.participant)+'|'+String(x.date)))
  return <>
    <SectionHeader eyebrow="WORKFORCE ENGAGEMENT" title="Participant intelligence" subtitle="Who contributed, when activity was observed, and which participants were consistently active."/>
    <div className="metrics-grid three"><Metric label="Regular participants" value={fmt(p.regular_count)} icon={Users} foot="Based on configured minimum active days"/><Metric label="Occasional participants" value={fmt(p.occasional_count)} icon={Users} foot="Below the regularity threshold" tint="orange"/><Metric label="Highest daily attendance" value={fmt(Math.max(0,...p.daily.map(x=>x.participants)))} icon={CalendarDays} foot="Unique participants on busiest day" tint="blue"/></div>
    <div className="two-panels">
      <Panel title="Participants active by day" subtitle="Daily unique participant count"><ChartWrap><LineChart data={p.daily} margin={{top:12,right:10,left:-25,bottom:0}}><CartesianGrid vertical={false} stroke="#e9eff4"/><XAxis dataKey="date" tickFormatter={shortDate} tick={{fontSize:11}} minTickGap={24}/><YAxis tick={{fontSize:11}} allowDecimals={false}/><Tooltip contentStyle={tooltipStyle}/><Line type="monotone" dataKey="participants" stroke={colors.primary} strokeWidth={2.8} dot={{r:3}}/></LineChart></ChartWrap></Panel>
      <Panel title="Days observed per participant" subtitle="Frequent versus infrequent participation"><HorizontalBars rows={active.slice(0,10)} nameKey="participant" valueKey="active_days" color={colors.blue}/></Panel>
    </div>
    <Panel title="Attendance heatmap" subtitle="Top participants by active days · last 30 observed calendar dates">
      {dates.length ? <div className="heatmap-container"><div className="heat-row"><span className="heat-id"/>{dates.map(d=><span className="heat-day" key={d} title={d}>{String(d).slice(8)}</span>)}</div>{subset.map(row=><div className="heat-row" key={row.participant}><span className="heat-id" title={row.participant}>{row.participant}</span>{dates.map(d=><span key={d} className={'heat-tile '+(lookup.has(row.participant+'|'+d)?'active':'')} title={`${row.participant} · ${d}`}/>)}</div>)}<div className="heat-legend"><span className="heat-tile"/> No events <span className="heat-tile active"/> Events observed</div></div> : <Empty/>}
    </Panel>
    <Panel title="Device activity" subtitle="Event volume and unique participants by device (locally visible identifiers only)" action={<button className="text-button" onClick={()=>downloadCsv('device_daily.csv',p.device_daily)}><ArrowDownToLine size={14}/> Export daily CSV</button>}>
      <DataTable rows={p.device_summary || []} max={12} columns={[{key:'device',label:'Device identifier'},{key:'participants',label:'Participants'},{key:'events',label:'Events'},{key:'hours',label:'Hours',digits:2}]}/>
    </Panel>
    <Panel title="Participant details" subtitle="Tracked duration and active-day coverage" action={<button className="text-button" onClick={()=>downloadCsv('participants.csv',active)}><ArrowDownToLine size={15}/> Export CSV</button>}>
      <DataTable rows={active} max={24} columns={[{key:'participant',label:'Participant'},{key:'active_days',label:'Active days'},{key:'events',label:'Events'},{key:'hours',label:'Hours',digits:2},{key:'attendance_type',label:'Attendance',render:v=><Tag tone={v==='Regular'?'positive':'warning'}>{v}</Tag>},{key:'first_seen',label:'First observed'},{key:'last_seen',label:'Last observed'}]}/>
    </Panel>
  </>
}
function ApplicationsPage({r}) {
  const a=r.applications, t=pivot(a.daily), apps=a.by_app || []
  const titles=r.titles.categories
  return <>
    <SectionHeader eyebrow="WORK APPLICATION ANALYSIS" title="Application intelligence" subtitle="Understand where time is spent, how usage shifts by day, and which screen-title categories dominate."/>
    <div className="metrics-grid three"><Metric label="Process app hours" value={`${fmt(apps.filter(x=>x.app_type==='Process').reduce((s,x)=>s+x.hours,0),1)}h`} icon={Database} foot="Configured business process apps"/><Metric label="Non-process hours" value={`${fmt(apps.filter(x=>x.app_type==='Non-process').reduce((s,x)=>s+x.hours,0),1)}h`} icon={Grid2X2} foot="Other classified applications" tint="orange"/><Metric label="Distinct applications" value={fmt(new Set(apps.map(x=>x.application)).size)} icon={HardDrive} foot="Across all categories" tint="blue"/></div>
    <Panel title="Daily application usage trend" subtitle="Process / non-process / unclassified time by observation date · hours">
      <ChartWrap height={330}><AreaChart data={t} margin={{top:13,right:15,left:-19,bottom:0}}><CartesianGrid stroke="#e5ecf7" vertical={false}/><XAxis dataKey="date" tickFormatter={shortDate} tick={{fontSize:11}} minTickGap={30}/><YAxis tick={{fontSize:11}}/><Tooltip contentStyle={tooltipStyle} formatter={x=>`${fmt(x,2)}h`}/><Legend/>{Object.keys(typeColors).map(x=><Area key={x} type="monotone" dataKey={x} stackId="1" fill={typeColors[x]} fillOpacity={.77} stroke={typeColors[x]}/>)}</AreaChart></ChartWrap>
    </Panel>
    <div className="two-panels">
      <Panel title="Top process applications" subtitle="Highest tracked duration"><HorizontalBars rows={apps.filter(x=>x.app_type==='Process').sort((x,y)=>y.hours-x.hours)} nameKey="application" valueKey="hours" suffix="h" max={9}/></Panel>
      <Panel title="Top non-process applications" subtitle="Highest tracked duration"><HorizontalBars rows={apps.filter(x=>x.app_type==='Non-process').sort((x,y)=>y.hours-x.hours)} nameKey="application" valueKey="hours" suffix="h" color={colors.secondary} max={9}/></Panel>
    </div>
    <Panel title="Screen title intelligence" subtitle="The screens of each application by tracked time (top 10 per application); text stays local and is never sent to AI" action={<button className="text-button" onClick={()=>downloadCsv('screen_titles_by_application.csv',titles)}><ArrowDownToLine size={15}/> Export CSV</button>}>
      {titles.length ? <><div className="two-panels in-panel"><HorizontalBars rows={titles.slice(0,8)} nameKey="category" valueKey="hours" suffix="h" color={colors.blue}/>
        <SummaryNote>Read the screens behind the hours of each application, e.g. which Excel workbooks or Outlook folders take the time. No fixed categories are applied, so this works for any process; validate the meaning with business SMEs.</SummaryNote></div>
      <DataTable rows={titles} max={30} columns={[{key:'application',label:'Application'},{key:'category',label:'Screen / window title'},{key:'events',label:'Events'},{key:'hours',label:'Hours',digits:2}]}/></>
      : <Empty>No screen / window title column is mapped. Map one in Data & Settings to see the screens of each application.</Empty>}
    </Panel>
    <Panel title="Application usage details" subtitle="Time, activity and participant coverage by application" action={<button className="text-button" onClick={()=>downloadCsv('application_usage.csv',apps)}><ArrowDownToLine size={15}/> Export CSV</button>}>
      <DataTable rows={apps} max={30} columns={[{key:'application',label:'Application'},{key:'app_type',label:'Type',render:v=><Tag tone={v==='Process'?'positive':v==='Non-process'?'warning':'neutral'}>{v}</Tag>},{key:'participants',label:'Participants'},{key:'events',label:'Events'},{key:'hours',label:'Hours',digits:2}]}/>
    </Panel>
  </>
}
function QualityPage({r}) {
  const q = r.quality, o = r.overview
  return <>
    <SectionHeader eyebrow="DATA RELIABILITY" title="Coverage & data quality" subtitle="Interpret the data limitations before presenting effort, case coverage, or process metrics."/>
    <div className="metrics-grid four">
      <Metric label="Uploaded source rows" value={fmt(q.source_rows)} icon={Database}/>
      <Metric label="Analyzed events" value={fmt(q.valid_timestamp_rows)} icon={CheckCircle2} tint="blue"/>
      <Metric label="Dropped timestamps" value={fmt(q.invalid_timestamp_rows_dropped)} icon={CircleAlert} tint="orange"/>
      <Metric label="Case-ID coverage" value={`${fmt(o.case_event_coverage_pct,1)}%`} icon={GitBranch}/>
      <Metric label="Complete L1/L2/L3 coverage" value={`${fmt(r.process_discovery_route?.complete_hierarchy_pct,1)}%`} icon={Workflow} foot={r.process_discovery_route?.route==='ai_discovery'?'AI discovery recommended':'Observed hierarchy eligible'} tint="blue"/>
    </div>
    <Panel title="Data preparation checks" subtitle="Every analyzed row has a parseable timestamp; event-level case coverage is not transaction coverage.">
      <div className="data-quality-grid">
        <div><span>Unclassified app events</span><strong>{fmt(q.unclassified_app_events)}</strong></div>
        <div><span>Negative durations replaced</span><strong>{fmt(q.negative_durations_replaced_with_zero)}</strong></div>
        <div><span>Duration method</span><strong>{q.duration_method}</strong></div>
        <div><span>Calendar span</span><strong>{fmt(o.days)} days</strong></div>
        <div><span>Unique devices</span><strong>{fmt(o.devices)}</strong></div>
        <div><span>Observed cases</span><strong>{fmt(o.cases)}</strong></div>
        <div><span>Hierarchy routing threshold</span><strong>{fmt(r.process_discovery_route?.threshold_pct)}%</strong></div>
      </div>
    </Panel>
    <SummaryNote warn>{q.duration_hours_are_estimated ? 'Hours are inferred from capped event gaps and should not be presented as exact productive time.' : 'Source durations are used as provided or calculated from end timestamps; verify definitions and overlap with the capture provider.'} Missing case IDs restrict true case-level mining; no-case flows are navigational patterns.</SummaryNote>
  </>
}
const insightsTabs = [
  ['overview', LayoutDashboard, 'Overview'],
  ['participants', Users, 'Participants & devices'],
  ['applications', Grid2X2, 'Applications & titles'],
  ['interactions', Activity, 'User interactions'],
  ['quality', ShieldCheck, 'Data quality'],
]
function DataInsightsPage({r, onNav}) {
  const [tab,setTab] = useState('overview')
  const go = target => insightsTabs.some(t=>t[0]===target) ? setTab(target) : onNav(target)
  return <>
    <div className="workspace-header"><div className="workspace-kicker">01 / DETERMINISTIC ANALYTICS</div><h1>Data Insights</h1><p>All event-based calculations together: data footprint, workforce, applications, interactions and quality. No AI needed.</p></div>
    <ScopeKpis overview={r.overview} quality={r.quality}/>
    <div className="section-tabs" role="tablist" aria-label="Data insights sections">{insightsTabs.map(([id,Icon,label])=><button role="tab" aria-selected={tab===id} className={tab===id?'selected':''} key={id} onClick={()=>setTab(id)}><Icon size={15}/>{label}</button>)}</div>
    {tab==='overview' && <OverviewPage r={r} onNav={go}/>}
    {tab==='participants' && <ParticipantsPage r={r}/>}
    {tab==='applications' && <ApplicationsPage r={r}/>}
    {tab==='interactions' && <InteractionsPage r={r}/>}
    {tab==='quality' && <QualityPage r={r}/>}
  </>
}
function ProcessPage({r,cfg,onReanalyze,onView,onRefresh,onResults,busy,meta}) {
  const [mode,setMode]=useState(r.case.summary.count > 0 ? 'case' : 'navigation')
  const [section,setSection]=useState('observed')
  const [budget,setBudget]=useState('compact')
  const [scope,setScope]=useState(r.case.summary.count > 0 ? 'case' : 'navigation')
  const [report,setReport]=useState(null)
  const [pendingMapView,setPendingMapView]=useState(null)
  const [nodeCoverage,setNodeCoverage]=useState(100)
  const [pathCoverage,setPathCoverage]=useState(90)
  const [flowMode,setFlowMode]=useState(r.case.summary.count > 0 ? 'intended' : 'dominant')
  const [graphDirection,setGraphDirection]=useState('TB')
  const [appLines,setAppLines]=useState(4)
  const [selectedStage,setSelectedStage]=useState(null)
  const aiRequestSeq = useRef(0)
  const option = r.ai.map_options?.[scope]?.[budget]
  const aiReady = Boolean(r.ai?.ready)
  const mapReq = useExactRequest(meta.dataset_id, 'map', () => api.mapPrepare(meta.dataset_id, {scope, budget}), [scope, budget, option?.fingerprint], aiReady && section==='enhance' && Boolean(option))
  useEffect(()=>{aiRequestSeq.current += 1;setReport(null)
    if (aiReady && section==='enhance') api.mapSaved(meta.dataset_id, scope, budget).then(d=>{if(d?.saved?.report && d.saved.fingerprint===d.fingerprint)setReport(d.saved.report)}).catch(()=>{})},[scope,budget,option?.fingerprint,section])
  useEffect(()=>{if(!busy)setPendingMapView(null)},[busy,cfg.case_granularity,cfg.navigation_view])
  const isCase=mode==='case'; const d = isCase?r.case:r.navigation
  const metric = d.summary
  const confirmedView = r.discovery_settings?.[mapViewField(mode)] ?? (isCase ? cfg.case_granularity : cfg.navigation_view)
  const selectedView = pendingMapView?.mode === mode ? pendingMapView.value : confirmedView
  const options = mapViewOptions(mode, r.case.hierarchy)
  const hierarchyWarning = mapSelectionWarning(mode, selectedView, r.case.hierarchy)
  const missingLevel3 = isCase && r.case.summary.count > 0 && r.case.hierarchy?.level3?.populated_events === 0
  // Keep the old map visible while the new view is being calculated; remount only after response.
  const mapBaseIdentity = graphIdentity(r.dataset_id,mode,confirmedView,d.nodes,d.edges)
  const mapIdentity = mapBaseIdentity + `:${nodeCoverage}:${pathCoverage}:${graphDirection}:${appLines}:${flowMode}`
  useEffect(()=>{setSelectedStage(null)},[mapBaseIdentity])
  const activeStage = isCase && d.nodes.find(n=>n.stage===selectedStage)
  function changeMapView(value) {
    if (busy || value === selectedView) return
    setPendingMapView({mode,value})
    onView({[mapViewField(mode)]:value})
  }
  async function enhanceMap() {
    const seq=++aiRequestSeq.current
    setReport(null)
    const data=await api.mapGenerate(meta.dataset_id,{scope,budget})
    if (seq===aiRequestSeq.current) setReport(data.report)
  }
  if (r.process_discovery_route?.route === 'ai_discovery') {
    return <AIDiscoveryPage analysis={r} datasetId={meta.dataset_id} onRefresh={onRefresh}/>
  }
  return <>
    <div className="workspace-header"><div className="workspace-kicker">02 / PROCESS DISCOVERY</div><h1>Process Map</h1><p>The observed hierarchy map now shows each stage's application hours. Select a node to interpret grouped activities and screen titles with optional, privacy-reviewed AI.</p></div>
    <ScopeKpis overview={r.overview} quality={r.quality}/>
    <div className="section-tabs" role="tablist" aria-label="Process map workspace">
      <button role="tab" aria-selected={section==='observed'} className={section==='observed'?'selected':''} onClick={()=>setSection('observed')}><GitBranch size={16}/>Observed map</button>
      <button role="tab" aria-selected={section==='enhance'} className={section==='enhance'?'selected':''} onClick={()=>setSection('enhance')}><Sparkles size={16}/>AI enhancement (optional)</button>
    </div>
    {section==='observed' ? <>
      <SectionHeader eyebrow="EVIDENCE FROM LOCAL DATA" title="Basic process discovery" subtitle="Choose the evidence type and level of detail. Case flows are distinct from no-case navigation."/>
      <div className="pill-tabs"><button disabled={busy} aria-pressed={isCase} className={isCase?'active':''} onClick={()=>{setPendingMapView(null);setMode('case');setFlowMode('intended')}}><GitBranch size={17}/> With case ID <Tag>{fmt(r.case.summary.count)} cases</Tag></button><button disabled={busy} aria-pressed={!isCase} className={!isCase?'active':''} onClick={()=>{setPendingMapView(null);setMode('navigation');if(flowMode==='intended')setFlowMode('dominant')}}><Workflow size={17}/> Without case ID <Tag>{fmt(r.navigation.summary.sessions)} sessions</Tag></button></div>
      {isCase ? <div className="metrics-grid four"><Metric label="Observed cases" value={fmt(metric.count)} icon={GitBranch}/><Metric label="Median elapsed time" value={`${fmt(metric.median_elapsed_hours,1)}h`} icon={CalendarDays} foot="First to last event; not work time" tint="blue"/><Metric label="Mean case handoffs" value={fmt(metric.mean_handoffs,2)} icon={Users} tint="orange"/><Metric label="Cases with revisits" value={`${fmt(metric.repeat_case_pct,1)}%`} icon={RefreshCcw} tint="violet"/></div> : <div className="metrics-grid three"><Metric label="No-case events" value={fmt(metric.no_case_events)} icon={Activity}/><Metric label="Navigation sessions" value={fmt(metric.sessions)} icon={CalendarDays} tint="blue"/><Metric label="Median session duration" value={`${fmt(metric.median_session_minutes,1)} min`} icon={Workflow} tint="orange"/></div>}
      <Panel title={isCase?'Observed case process map':'Observed no-case navigation map'} subtitle={isCase?'Case-ID ordered direct-follows transitions. Node labels depend on hierarchy mapping.':'Participant-based sessions. Navigation cannot establish a true transaction-level PO process.'} action={<div className="graph-options"><label className="map-select-label" htmlFor="process-map-detail">Map detail</label><select id="process-map-detail" aria-label={isCase?'Case map detail level':'Navigation map detail level'} value={selectedView} onChange={e=>changeMapView(e.target.value)} disabled={busy}>{options.map(item=><option key={item.value} value={item.value} disabled={item.disabled}>{item.label}{item.disabled?' (no mapped events)':''}</option>)}</select></div>}>
        <div className="map-view-status" aria-live="polite"><span className="map-view-badge"><GitBranch size={14}/>{isCase?'CASE-BASED':'NAVIGATION'}</span><span>Business hierarchy view: <strong>{options.find(x=>x.value===selectedView)?.label || selectedView}</strong></span><span>{fmt(d.nodes.length)} steps · {fmt(d.edges.length)} transitions</span>{busy && <span className="map-updating"><LoaderCircle size={14} className="spin"/> Recalculating map…</span>}</div>
        {hierarchyWarning && <SummaryNote warn>{hierarchyWarning}</SummaryNote>}
        {missingLevel3 && selectedView !== 'level3' && selectedView !== 'level3 + activity' && <SummaryNote warn>Level 3 options are unavailable because the case-linked events have no Level 3 values. Check the source-column mapping in Data & Settings. Activity alias remains available.</SummaryNote>}
        {!isCase && <SummaryNote warn>No-case arrows are participant navigation, not confirmed business-case handoffs.</SummaryNote>}
        <div className="business-graph-controls">
          <label>Connections<select aria-label="Process map connection view" value={flowMode} onChange={e=>setFlowMode(e.target.value)}>{isCase&&<option value="intended">Intended flow + observed (recommended)</option>}<option value="dominant">{isCase?`Most common path${d.variants?.[0]?.share_pct!=null?` (${fmt(d.variants[0].share_pct,1)}% of cases)`:''}`:'Strongest route (one route)'}</option><option value="all">All transitions (detailed)</option></select></label>
          {flowMode==='all'&&<label>Node coverage <strong>{nodeCoverage}%</strong><input type="range" min="20" max="100" step="5" value={nodeCoverage} onChange={e=>setNodeCoverage(Number(e.target.value))}/></label>}
          {(flowMode==='all'||(flowMode==='intended'&&isCase))&&<label>{flowMode==='intended'?'Deviations shown':'Path coverage'} <strong>{pathCoverage}%</strong><input type="range" min="20" max="100" step="5" value={pathCoverage} onChange={e=>setPathCoverage(Number(e.target.value))}/></label>}
          <label>Direction<select aria-label="Map direction" value={graphDirection} onChange={e=>setGraphDirection(e.target.value)}><option value="TB">Top to bottom</option><option value="LR">Left to right</option></select></label>
          {isCase&&<label>Applications in each node<select aria-label="Applications per node" value={appLines} onChange={e=>setAppLines(Number(e.target.value))}><option value={4}>Top 4 (readable)</option><option value={8}>Top 8</option><option value={9999}>All applications</option></select></label>}
        </div>
        <FlowMap key={mapIdentity} nodes={d.nodes} edges={d.edges} boundaries={isCase?d.boundaries:[]} variants={isCase?d.variants:[]} kind={mode} detail={confirmedView} flowMode={flowMode} nodeCoverage={nodeCoverage} pathCoverage={pathCoverage} direction={graphDirection} appLines={appLines} onNodeSelect={isCase?setSelectedStage:null} selectedStage={selectedStage} intended={isCase?d.intended:null}/>
        {isCase&&flowMode==='intended'&&d.intended?.order?.length>0&&<IntendedOrderEditor key={mapBaseIdentity+':'+(d.intended.at||'')} datasetId={r.dataset_id} granularity={confirmedView} intended={d.intended} onSaved={onResults} disabled={busy}/>}
        {isCase && <div className="stage-map-hint"><Sparkles size={15}/> Select a business-stage node to see every application and its hours, then prepare an AI summary of its activity aliases and screen titles.</div>}
        <p className="chart-caption">{isCase&&flowMode==='intended'?'Intended flow + observed: the stages in their intended order (dashed blue spine; each arrow shows how many direct transitions were actually observed on it), with the strongest observed deviations (skips, loops back, other routes) in orange. Without an approved order, the order is proposed from the data (the typical position of each stage in the cases): review it below and approve it. Most common path shows the single most frequent case path and its share of cases; All transitions shows every observed transition.':<>Dominant flow shows a single route: for case-linked data, the most frequent observed case variant; otherwise, a connected chain of strong recorded transitions (not proof of one end-to-end case). Counts on arrows in a case variant reflect total observed direct-follow transitions, while the route's case count is shown above. Revisited stages can appear twice so the route stays readable. Switch to All transitions to inspect branches, rework, and alternative flows. Nodes continue to show application hours across the full analysis population, not only the dominant route. Zoom or select a node for more detail.</>}</p>
      </Panel>
      {isCase && activeStage && <StageInsightPanel key={`${r.dataset_id}:${confirmedView}:${activeStage.stage}`} datasetId={r.dataset_id} stage={activeStage.stage} granularity={confirmedView} applications={activeStage.applications||[]} activities={activeStage.activities||[]} aiReady={aiReady} aiReason={r.ai?.reason} aiStatus={r.ai_status}/>}
      <div className="two-panels"><Panel title="Frequent steps" subtitle="Event count by step"><HorizontalBars rows={d.nodes.slice(0,10)} nameKey="stage" valueKey="events"/></Panel><Panel title="Frequent transitions" subtitle="Ordered, observed direct-follows relationships"><DataTable rows={d.edges} max={12} columns={[{key:'source',label:'From'},{key:'target',label:'To'},{key:'count',label:'Transitions'}]}/></Panel></div>
      {isCase && <div className="two-panels"><Panel title="Observed case variants" action={<button className="text-button" onClick={()=>downloadCsv('process_variants.csv',d.variants)}><ArrowDownToLine size={14}/> CSV</button>}><DataTable rows={d.variants} max={10} columns={[{key:'path',label:'Variant'},{key:'cases',label:'Cases'}]}/></Panel><Panel title="Case performance sample" action={<button className="text-button" onClick={()=>downloadCsv('case_metrics_sample.csv',d.cases)}><ArrowDownToLine size={14}/> CSV</button>}><DataTable rows={d.cases} max={10} columns={[{key:'case_id',label:'Case ID'},{key:'events',label:'Events'},{key:'elapsed_hours',label:'Elapsed h',digits:1},{key:'handoffs',label:'Handoffs'},{key:'repeat_visits',label:'Revisits'}]}/></Panel></div>}
    </> : <>
      <SectionHeader eyebrow="PRIVACY & TOKEN CONTROL" title="Enhance the map with AI" subtitle="Keep the low-cost aggregated view, or add a reviewable masked sample of actual event-level activity and titles."/>
      <div className="cost-explainer"><div><strong><ShieldCheck size={17}/> Review before AI</strong><p>Only masked aggregates are sent, never event rows, and only after a named reviewer approves the exact request.</p></div><div><strong><Zap size={17}/> One request</strong><p>Local analysis still uses the full dataset; the AI receives only the exact approved JSON.</p></div><div><strong><BarChart3 size={17}/> Token-aware</strong><p>Choose a compact or detailed profile; actual model tokens and quotas can differ.</p></div></div>
      {!aiReady && <NotReady>{r.ai?.reason || 'The AI summary is not available yet.'}</NotReady>}
      <div className="two-panels ai-layout">
        <Panel title="1. Choose summary size and inspect" subtitle="The backend generates both options from the same privacy-controlled aggregate.">
          <label className="field-label" htmlFor="map-scope">Evidence scope</label>
          <select id="map-scope" value={scope} onChange={e=>setScope(e.target.value)} disabled={mapReq.loading}><option value="case" disabled={r.case.summary.count===0}>Observed cases (Case ID available)</option><option value="navigation" disabled={r.navigation.summary.sessions===0}>No-case navigation (hypothesis only)</option><option value="combined">Both evidence types (larger)</option></select>
          <label className="field-label" htmlFor="map-budget">Summary profile</label>
          <select id="map-budget" value={budget} onChange={e=>setBudget(e.target.value)} disabled={mapReq.loading}><option value="compact">Compact · lower token use (recommended)</option><option value="detailed">Detailed · more frequent paths</option></select>
          <div className="privacy-details"><div><span>Base summary tokens</span><strong>{fmt(option?.approx_input_tokens)}</strong></div><div><span>Network requests</span><strong>1 when approved</strong></div><div><span>Event-level evidence</span><strong>Never sent</strong></div><div><span>Graph nodes (case / navigation)</span><strong>{option?.payload?.case_flow?.nodes?.length || 0} / {option?.payload?.no_case_navigation?.nodes?.length || 0}</strong></div></div>
          <SummaryNote warn>Approximate token figures exclude model instructions, output and API overhead; they are not a price quote. The summary omits low-frequency paths. AI suggestions remain hypotheses.</SummaryNote>
          {mapReq.packages.length ? <ExactRequest req={mapReq} file={`process_map_${scope}_${budget}_approved_request.json`}/> : <>
          <div className="json-label">AGGREGATED BASE SUMMARY</div><pre className="json-preview">{JSON.stringify(option?.payload || {},null,2)}</pre>
          {option?.fingerprint && <div className="fingerprint"><LockKeyhole size={13}/> SHA-256: <code>{option.fingerprint.slice(0,20)}…</code></div>}</>}
        </Panel>
        <div className="ai-side"><Panel title="2. Approve and generate" subtitle="Only the selected summary will be transmitted to the configured AI provider.">
          <ApproveSend jobId={meta.dataset_id} kind="map" req={mapReq} ai={r.ai_status} disabled={!aiReady || !option} icon={Sparkles} label="Generate conceptual map" onSend={enhanceMap}
            consent={`I've reviewed this exact ${scope} / ${budget} request and approve sending it to the configured AI provider.`}/>
          <p className="input-help">No automatic request occurs. Your approval, name and the request's SHA-256 are recorded; a changed request needs a new approval. Do not submit sensitive company data without authorization.</p>
        </Panel><Panel title="What the model can infer" subtitle="Interpretation—not replacement of evidence"><ul className="insight-list"><li>Likely generic stage sequence and possible loops</li><li>Possible relationships between frequent transitions</li><li>What needs SME confirmation</li><li>Limitations from missing case IDs and anonymized labels</li></ul></Panel></div>
      </div>
      {report && <div className="ai-report"><div className="report-heading"><Sparkles size={20}/><h2>AI-enhanced conceptual map</h2><button className="text-button" onClick={()=>downloadJson('ai_conceptual_process_map.json',report)}><ArrowDownToLine size={15}/> JSON</button></div>
        <Panel title={report.headline || 'Suggested process hypothesis'}><p className="summary-prose">{report.explanation}</p><div className="legend-inline"><Tag tone="warning">Not an observed case flow</Tag><Tag>Confidence: {report.confidence}</Tag></div><FlowMap nodes={report.proposed_steps || []} edges={report.proposed_edges || []} ai/></Panel>
        <div className="two-panels"><Panel title="Evidence used"><ul className="insight-list">{report.evidence?.map((item,i)=><li key={i}>{item}</li>)}</ul></Panel><Panel title="Limits and SME validation"><ul className="insight-list">{report.limitations?.map((item,i)=><li key={i}>{item}</li>)}</ul></Panel></div>
      </div>}
    </>}
  </>
}
function IntendedOrderEditor({datasetId,granularity,intended,onSaved,disabled}) {
  const [order,setOrder]=useState(intended.order)
  const [by,setBy]=useState(()=>{try{return localStorage.getItem('pm_reviewer')||''}catch{return ''}})
  const [saving,setSaving]=useState(false),[error,setError]=useState('')
  const changed=order.join('\u0000')!==intended.order.join('\u0000')
  // Level 3: steps move only inside their stage; the stage order is approved at Level 2 and counts for both levels
  const inStage=granularity==='level3'||granularity==='level3 + activity'
  const parent=x=>granularity==='level3 + activity'?x.split(' · ')[0]:(x.includes(' / ')?x.slice(0,x.lastIndexOf(' / ')):'')
  const canMove=(i,dir)=>{const j=i+dir;return j>=0&&j<order.length&&(!inStage||parent(order[i])===parent(order[j]))}
  const move=(i,dir)=>{if(!canMove(i,dir))return;const j=i+dir;const next=[...order];[next[i],next[j]]=[next[j],next[i]];setOrder(next)}
  async function save(){
    setSaving(true);setError('')
    try{try{localStorage.setItem('pm_reviewer',by)}catch{/* private window */}
      onSaved(await api.saveIntended(datasetId,{granularity,order,by:by.trim()}))}
    catch(e){setError(e.message)}finally{setSaving(false)}
  }
  return <div className="discovery-sequence-panel intended-order-panel">
    <div className="discovery-sequence-heading"><div><strong>Intended order of the stages · {intended.source==='approved'?`approved by ${intended.by} · ${String(intended.at||'').slice(0,10)}${intended.derived_from?' (stage order approved at '+String(intended.derived_from).replace('level','Level ')+')':''}`:'proposed from the data, not approved yet'}</strong>
      <p>{fmt(intended.following_pct,1)}% of cases ({fmt(intended.following_cases)} of {fmt(intended.cases)}) never go back to an earlier stage of this order. {inStage?'The stages keep the order approved at Level 2; move the steps inside each stage, then approve. One approval counts for both levels.':'Move the stages into the order the process is meant to follow, then approve it with your name: the map and this share are recalculated, and Level 3 follows the same stage order.'}</p></div>
      <button type="button" className="text-button" onClick={()=>setOrder(intended.order)} disabled={!changed}>Reset order</button></div>
    <ol className="discovery-sequence-steps">{order.map((stage,index)=><li key={stage}>
      <span className="discovery-sequence-number">{index+1}</span><span className="discovery-sequence-name" title={stage}>{stage}</span>
      <div className="discovery-sequence-actions"><button type="button" title={`Move ${stage} earlier`} aria-label={`Move ${stage} earlier`} onClick={()=>move(index,-1)} disabled={!canMove(index,-1)}><ArrowRight size={15} style={{transform:'rotate(-90deg)'}}/></button><button type="button" title={`Move ${stage} later`} aria-label={`Move ${stage} later`} onClick={()=>move(index,1)} disabled={!canMove(index,1)}><ArrowRight size={15} style={{transform:'rotate(90deg)'}}/></button></div>
    </li>)}</ol>
    <div className="intended-approve-row"><input aria-label="Approved by" value={by} onChange={e=>setBy(e.target.value)} placeholder="Your name"/>
      <Button onClick={save} loading={saving} disabled={disabled||!by.trim()||(!changed&&intended.source==='approved')}><CheckCircle2 size={16}/> {intended.source==='approved'&&!changed?'Order approved':'Approve this intended order'}</Button></div>
    {error&&<StatusBanner onClose={()=>setError('')}>{error}</StatusBanner>}
  </div>
}
function InteractionsPage({r}) {
  const x=r.interaction
  return <>
    <SectionHeader eyebrow="BEHAVIORAL SIGNALS" title="User interactions" subtitle="Find fragmentation, application switching, repeated actions and potential manual-work hotspots."/>
    <div className="metrics-grid three"><Metric label="Application switches" value={fmt(x.switch_count)} icon={RefreshCcw} foot="Adjacent changes per participant/day"/><Metric label="Copy / paste events" value={fmt(x.copy_paste_count)} icon={ClipboardCopy} foot={x.copy_paste_basis?('From '+x.copy_paste_basis):'Keyword match on activity alias'} tint="orange"/><Metric label="Distinct activity types" value={fmt(x.top_activities.length)} icon={Activity} foot="Top activity aliases represented" tint="blue"/></div>
    <div className="two-panels">
      <Panel title="Daily app switching" subtitle="Changes between adjacent applications within a participant day">
        <ChartWrap><BarChart data={x.switch_daily} margin={{top:12,right:12,left:-25,bottom:0}}><CartesianGrid vertical={false} stroke="#e5ecf7"/><XAxis dataKey="date" tickFormatter={shortDate} tick={{fontSize:11}} minTickGap={22}/><YAxis tick={{fontSize:11}}/><Tooltip contentStyle={tooltipStyle}/><Bar dataKey="switches" fill={colors.primary} radius={[4,4,0,0]}/></BarChart></ChartWrap>
      </Panel>
      <Panel title="Top application handoffs" subtitle="User navigation, not case-level handoffs">
        <DataTable rows={x.switch_flows} max={12} columns={[{key:'from_application',label:'From'},{key:'application',label:'To'},{key:'switches',label:'Switches'}]}/>
      </Panel>
    </div>
    <div className="two-panels">
      <Panel title="Copy / paste signals" subtitle={x.copy_paste_basis?('By application and click, from '+x.copy_paste_basis):'Filtered activity aliases by application'}>{x.copy_paste?.length?<DataTable rows={x.copy_paste} max={18} columns={[{key:'application',label:'Application'},{key:'activity',label:'Action'},{key:'events',label:'Copy / paste actions'},{key:'hours',label:'Hours',digits:1}]}/>:<p className="input-help">No copy / paste signal in this file: it has no copy / paste count column and no click name says copy or paste.</p>}</Panel>
      <Panel title="Top activity aliases" subtitle="Most frequent recorded interactions"><HorizontalBars rows={x.top_activities.slice(0,10)} nameKey="activity" valueKey="events" color={colors.blue}/></Panel>
    </div>
    <SummaryNote warn>Switch counts and clipboard keyword matches indicate potential friction but do not prove wasted time or a valid automation business case. Validate with process experts.</SummaryNote>
  </>
}
function AIPage({r,meta,onResults}) {
  const [scopeBusy,setScopeBusy]=useState(false),[scopeError,setScopeError]=useState('')
  const scope=r.job?.readout_scope||'all'
  async function changeScope(value){setScopeBusy(true);setScopeError('');try{await api.readoutScope(meta.dataset_id,value);onResults(await api.analysis(meta.dataset_id))}catch(e){setScopeError(e.message)}finally{setScopeBusy(false)}}
  const [report,setReport]=useState(null)
  const [showPrevious,setShowPrevious]=useState(false)
  const context=r.ai?.transformation
  const ready=Boolean(context)
  const req=useExactRequest(meta.dataset_id,'readout',()=>api.readoutPrepare(meta.dataset_id),[context?.fingerprint],ready)
  // the saved readout always comes back on reload; when the evidence changed since, a note says so
  const [stale,setStale]=useState(false)
  useEffect(()=>{setReport(null);setStale(false);api.readout(meta.dataset_id).then(d=>{if(d?.readout?.report){setReport(d.readout.report);setStale(Boolean(d.stale))}}).catch(()=>{})},[meta.dataset_id,context?.fingerprint])
  async function generate(){
    setReport(null);setStale(false)
    const data=await api.readoutGenerate(meta.dataset_id)
    setReport(data.report)
  }
  return <>
    <div className="workspace-header"><div className="workspace-kicker">03 / AI TRANSFORMATION READOUT</div><h1>AI Analyst</h1><p>A stakeholder-ready, seven-section transformation storyline. Charts and KPIs are calculated locally; the AI proposes business interpretation, targeted interventions and a controlled to-be agent workflow, citing only the checked evidence.</p></div>
    <ScopeKpis overview={r.overview} quality={r.quality}/>
    <div className="privacy-banner"><div className="privacy-icon"><ShieldCheck size={24}/></div><div><h3>Evidence before AI</h3><p>Aggregated findings are always locally calculated. The exact outgoing request (masked aggregates and evidence IDs, never event rows) is shown below and is sent only after a named reviewer approves it. PDF rendering remains local.</p></div><Tag tone="positive">Review required</Tag></div>
    {!ready && <NotReady>{r.ai?.transformation_reason || r.ai?.reason || 'The readout evidence is not available yet.'}</NotReady>}
    {(()=>{const body=<div className="two-panels ai-layout">
      <Panel title="1. Review approved evidence" subtitle={`Readout summary • approximately ${fmt(req.task?.approx_tokens ?? context?.approx_input_tokens)} input tokens`}
         action={<button className="text-button" onClick={()=>downloadJson('transformation_approved_evidence.json',context?.payload)}><ArrowDownToLine size={14}/> Save JSON</button>}>
        <label className="field-label" htmlFor="readout-scope">Evidence scope</label>
        <select id="readout-scope" value={scope} disabled={scopeBusy||!r.overview.process_classification_available} onChange={e=>changeScope(e.target.value)}>
          <option value="all">All work (process and non-process)</option>
          <option value="process">Process work only (non-process hours left out)</option>
        </select>
        {!r.overview.process_classification_available&&<p className="input-help">Process-only needs a process / non-process split: map the flag column or tick the process applications in Data & Settings (no-case: approve the steps first).</p>}
        {scopeError&&<StatusBanner onClose={()=>setScopeError('')}>{scopeError}</StatusBanner>}
        <div className="privacy-details"><div><span>Analyzed events</span><strong>{fmt(r.overview.events)}</strong></div><div><span>Case coverage</span><strong>{fmt(r.overview.case_event_coverage_pct,1)}%</strong></div><div><span>Case IDs</span><strong>{fmt(r.overview.cases)}</strong></div><div><span>Evidence entries</span><strong>{fmt(context?.payload?.evidence_catalog?.length)}</strong></div></div>
        {req.packages.length ? <ExactRequest req={req} file="transformation_approved_request.json" label="EXACT OUTGOING REQUEST · AGGREGATES AND EVIDENCE IDS ONLY · NOTHING IS SENT UNTIL YOU APPROVE" edit={{jobId:r.dataset_id,kind:'readout'}}/> : <>
          <details><summary className="json-label json-toggle">▸ BASE AGGREGATE JSON</summary><pre className="json-preview">{JSON.stringify(context?.payload||{},null,2)}</pre></details></>}
      </Panel>
      <div className="ai-side"><Panel title="2. Generate the seven-section readout" subtitle="One AI call creates the proposed business storyline">
        <ApproveSend jobId={meta.dataset_id} kind="readout" req={req} ai={r.ai_status} disabled={!ready} icon={BrainCircuit} label="Generate transformation readout" onSend={generate}
          consent="I have reviewed the exact evidence request and approve transmitting it to the configured AI provider."/>
        <p className="input-help">Do not transmit confidential information without organizational approval. A failed generation is not silently retried; the approval stays valid while the evidence is unchanged.</p>
      </Panel>{!report&&<Panel title="Seven-part stakeholder story" subtitle="The storyline the readout follows"><div className="readout-outline">
        <span>01 / Business transformation objective and scope</span>
        <span>02 / Where work is concentrated</span>
        <span>03 / As-Is business-stage process</span>
        <span>04 / Effort, controls and handoffs</span>
        <span>05 / Evidence-linked interventions</span>
        <span>06 / Agent-driven to-be workflow</span>
        <span>07 / Outcomes, KPIs and scale decisions</span>
      </div></Panel>}</div>
    </div>
      // once a readout exists it comes first; reviewing the evidence and generating again is one click away
      return report?<details className="ai-redo"><summary>▸ Review the evidence or generate the readout again</summary>{body}</details>:body})()}
    {report&&stale&&<div className="summary-note warning">This is the saved readout. The data or the analysis changed after it was written, so some figures in its evidence may differ now; generate it again to refresh.</div>}
    {ready && r.stakeholder?.snapshot && <TransformationReadout key={context?.fingerprint} analysis={r} meta={meta} report={report}/>}
    {r.stakeholder?.snapshot && <><button className="text-button" onClick={()=>setShowPrevious(x=>!x)}>{showPrevious?'Hide':'Show'} previous four-page evidence-only report</button>
    {showPrevious&&<BusinessReadout analysis={r} meta={meta} aiReport={null}/>}</>}
  </>
}
function BusinessContextPanel({meta, cfg, setCfg, context, onContext}) {
  const b = cfg.business || {process_name:'', by:'', no_documents_reason:''}
  const [files,setFiles]=useState([]),[saving,setSaving]=useState(false),[error,setError]=useState(''),[note,setNote]=useState('')
  const linked = context?.context_done ? context?.process_name : ''
  const [known,setKnown]=useState([])
  useEffect(()=>{api.processes().then(x=>setKnown(x.map(p=>p.name))).catch(()=>{})},[])
  useEffect(()=>{if(context?.process_name&&!b.process_name)set('process_name',context.process_name)},[context?.process_name])
  const set = (k,v) => setCfg(s=>({...s,business:{...(s.business||{}),[k]:v}}))
  async function save() {
    setSaving(true);setError('');setNote('')
    try {
      let c = await api.context(meta.dataset_id, {...b, by:'', no_documents_reason:''})
      if (files.length) { const r = await api.addDocuments(meta.dataset_id, files); setNote((r.messages||[]).join(' ') || `${r.added.length} document(s) added.`); setFiles([]) }
      c = await api.context(meta.dataset_id, b)
      onContext(c)
      if (!c.context_done) setError('Add at least one process document, or write why there are none, and enter your name.')
    } catch(e){setError(e.message)} finally{setSaving(false)}
  }
  return <Panel title="Business context" subtitle="The process this data is about, and its documents (SOP, process description, interview notes) or why there are none. Required before the full analysis and the AI work.">
    <div className="mapping-grid">
      <label className="mapping-field"><span>Process name *</span><input list="studio-known-processes" value={linked || b.process_name} disabled={Boolean(linked)} onChange={e=>set('process_name',e.target.value)} placeholder="E.g. Purchase order handling"/><datalist id="studio-known-processes">{known.map(n=><option key={n} value={n}/>)}</datalist></label>
      <label className="mapping-field"><span>Your name *</span><input value={b.by} onChange={e=>set('by',e.target.value)} placeholder="Recorded with the confirmation"/></label>
    </div>
    <label className="field-label">Process documents (.docx, .pdf, .txt, .md, .vtt)</label>
    <input type="file" multiple accept=".docx,.pdf,.txt,.md,.vtt,.srt" onChange={e=>setFiles(Array.from(e.target.files||[]))}/>
    {context?.documents?.length>0 && <p className="input-help">Documents for this process: {context.documents.join(', ')}</p>}
    <label className="field-label">No documents? Say why</label>
    <input value={b.no_documents_reason} onChange={e=>set('no_documents_reason',e.target.value)} placeholder="E.g. no SOP exists yet; steps will be agreed with the SME"/>
    <div className="save-config"><SummaryNote>{context?.context_done ? `Confirmed by ${context.business_context?.by} · ${context.business_context?.status==='documents'?`${context.business_context.documents} document(s)`:'no documents: '+(context.business_context?.reason||'')}` : 'Not confirmed yet: process maps and AI work need it.'}</SummaryNote>
      <Button loading={saving} onClick={save} variant="outline"><CheckCircle2 size={16}/> Save business context</Button></div>
    {note && <SummaryNote>{note}</SummaryNote>}
    {error && <StatusBanner onClose={()=>setError('')}>{error}</StatusBanner>}
  </Panel>
}
function DataSettings({meta, cfg, setCfg, onRun, busy, context, onContext, firstRun}) {
  const [orgInput,setOrgInput]=useState((cfg.organization_terms||[]).join(', '))
  const nameOptions = meta.columns.map(x=>x.name)
  const choices = meta.applications || []
  const hasFlag = Boolean(cfg.mapping.process_flag)
  return <>
    <SectionHeader eyebrow="DATA CONFIGURATION" title="Column mapping & discovery settings" subtitle="Check the identified fields, duration units and process-application classification before regenerating your results."/>
    {firstRun && <SummaryNote>Nothing has been analysed yet. Check the column mapping (case ID included), the business context and the settings below, then click <strong>Analyze data</strong> at the bottom.</SummaryNote>}
    <div className="metrics-grid three"><Metric label="Uploaded event rows" value={fmt(meta.row_count)} icon={Database}/><Metric label="Detected columns" value={fmt(meta.columns.length)} icon={Grid2X2} tint="blue"/><Metric label="Available applications" value={fmt(choices.length)} icon={HardDrive} tint="orange"/></div>
    <Panel title="Source column mapping" subtitle="The four starred fields are mandatory. Optional case and hierarchy columns activate case-based discovery.">
      <div className="mapping-grid">{schemaFields.map(([field,label])=><label className="mapping-field" key={field}><span>{label}</span><select value={cfg.mapping[field] || ''} onChange={e=>setCfg(s=>({...s,mapping:{...s.mapping,[field]:e.target.value||null}}))}><option value="">— Not mapped —</option>{nameOptions.map(col=><option key={col} value={col}>{col}</option>)}</select></label>)}</div>
      {meta.detection?.message && <SummaryNote>{meta.mode==='case'?'Case ID mode':'No case ID mode'} · {meta.detection.message}</SummaryNote>}
    </Panel>
    <BusinessContextPanel meta={meta} cfg={cfg} setCfg={setCfg} context={context} onContext={onContext}/>
    <div className="two-panels">
      <Panel title="Time and participation logic" subtitle="Choose how to interpret the event measurements">
        <label className="field-label">Duration unit (if available)</label><select value={cfg.duration_unit} onChange={e=>setCfg(s=>({...s,duration_unit:e.target.value}))}>{['seconds','milliseconds','minutes','hours'].map(x=><option key={x}>{x}</option>)}</select>
        <label className="field-label">Max inferred gap (seconds)</label><input type="number" min="15" max="3600" value={cfg.duration_cap_seconds} onChange={e=>setCfg(s=>({...s,duration_cap_seconds:Number(e.target.value)}))}/>
        <label className="field-label">Regular participant minimum active days</label><input type="number" min="1" max="365" value={cfg.min_active_days} onChange={e=>setCfg(s=>({...s,min_active_days:Number(e.target.value)}))}/>
        <label className="field-label">No-case session gap (minutes)</label><input type="number" min="1" max="240" value={cfg.session_gap_minutes} onChange={e=>setCfg(s=>({...s,session_gap_minutes:Number(e.target.value)}))}/>
      </Panel>
      <Panel title="Process application classification" subtitle="Prefer a reliable source flag; otherwise manually identify the business applications">
        <label className="checkbox-row"><input type="checkbox" disabled={!hasFlag} checked={Boolean(cfg.use_process_flag&&hasFlag)} onChange={e=>setCfg(s=>({...s,use_process_flag:e.target.checked}))}/><span>Use mapped process / non-process flag {hasFlag?'':'(not mapped)'}</span></label>
        {(!cfg.use_process_flag || !hasFlag) && <><div className="field-label">Select all applications considered process-related</div><div className="app-checklist">{choices.map(app=><label className="app-checkbox" key={app}><input type="checkbox" checked={cfg.process_apps.includes(app)} onChange={e=>setCfg(s=>({...s,process_apps:e.target.checked?[...s.process_apps,app]:s.process_apps.filter(x=>x!==app)}))}/><span>{app}</span></label>)}</div><p className="input-help">No apps selected = Unclassified rather than assuming all apps are non-process.</p></>}
        <p className="input-help">Once the process has approved steps, process time is the time linked to those steps (as on the earlier pages); the flag or the ticked applications are used until then.</p>
        <label className="field-label">Organization, person, client, project or other confidential terms to mask (comma separated)</label><input value={orgInput} onChange={e=>{setOrgInput(e.target.value);setCfg(s=>({...s,organization_terms:e.target.value.split(',').map(x=>x.trim()).filter(Boolean)}))}} placeholder="E.g. client names, supplier names, internal project codenames"/>
        <p className="input-help">Re-run analysis after editing these terms. Pattern-based redaction cannot reliably identify every personal name or confidential reference; always review the final outgoing JSON.</p>
      </Panel>
    </div>
    <div className="save-config"><SummaryNote>Re-analysis recalculates all dashboards using the updated mappings and settings. Any previous AI approval will be reset when the aggregate payload changes.</SummaryNote><Button loading={busy} onClick={()=>onRun()}><RefreshCcw size={16}/> {firstRun?'Analyze data':'Re-analyze data'}</Button></div>
  </>
}
function StartScreen({onUpload,busy}) {
  const [dragging,setDragging]=useState(false),input=useRef(null)
  const handleFiles=files=>{const valid=Array.from(files || []).filter(x=>/\.(parquet|csv|xlsx)$/i.test(x.name));if(valid.length)onUpload(valid)}
  return <div className="start-screen"><div className="hero-eyebrow"><span/> LOCAL-FIRST PROCESS INTELLIGENCE PLATFORM</div><h1>From raw events to<br/><em>process understanding.</em></h1><p>Upload your Parquet event logs to explore participants, application usage, process traces, navigation behavior, and privacy-reviewed AI findings.</p>
    <div className={'upload-box '+(dragging?'dragging':'')} onDragOver={e=>{e.preventDefault();setDragging(true)}} onDragLeave={()=>setDragging(false)} onDrop={e=>{e.preventDefault();setDragging(false);handleFiles(e.dataTransfer.files)}}>
      <div className="upload-icon"><FileUp size={27}/></div><h3>Drop Parquet files to start</h3><span>Supports multiple .parquet files with the same or overlapping schemas</span>
      <input ref={input} type="file" accept=".parquet,.csv,.xlsx" multiple hidden onChange={e=>handleFiles(e.target.files)}/><Button onClick={()=>input.current.click()} disabled={busy}><FileUp size={16}/> Choose files</Button>
    </div>
    <div className="feature-trio"><div><ShieldCheck size={20}/><strong>Local data processing</strong><span>Your full source files stay with the local Python backend; only masked aggregates may be sent to AI, after a named approval</span></div><div><GitBranch size={20}/><strong>Coverage-gated process maps</strong><span>Observed hierarchy at sufficient coverage; otherwise opt-in AI business discovery</span></div><div><Sparkles size={20}/><strong>Opt-in AI intelligence</strong><span>Review the exact request and approve it by name before any external call</span></div></div>
  </div>
}
function App() {
  const [page,setPage]=useState('insights'),[meta,setMeta]=useState(null),[config,setConfig]=useState(null),[results,setResults]=useState(null)
  const [busy,setBusy]=useState(false),[status,setStatus]=useState(''),[error,setError]=useState('')
  const [context,setContext]=useState(null),[health,setHealth]=useState(null)
  const analysisRequestSeq=useRef(0)
  useEffect(()=>{api.health().then(setHealth).catch(()=>setHealth({ok:false}))},[])
  const [opening,setOpening]=useState(false)
  async function openDataset(id, wantPage) {
    ++analysisRequestSeq.current
    setOpening(true);setBusy(true);setStatus('Opening the dataset…');setError('');setResults(null);setContext(null)
    try{
      const m=await api.dataset(id)
      let opts; try{opts={...buildOptions(m),...(await api.options(id))}}catch{opts=buildOptions(m)}
      // the saved Business context comes back too, also before the first analysis
      try{const c=await api.contextGet(id);setContext(c);if(c.process_name&&!opts.business?.process_name)opts.business={...(opts.business||{}),process_name:c.process_name,by:c.business_context?.by||'',no_documents_reason:c.business_context?.reason||''}}catch{/* no context yet */}
      setMeta(m);setConfig(opts)
      try{setResults(await api.analysis(id));setPage(PAGES.has(wantPage)?wantPage:'insights')}catch{setPage(wantPage==='library'?'library':'settings')}
    }catch(e){setError('This dataset is not available any more: '+e.message);history.replaceState(null,'',window.location.pathname)}
    finally{setBusy(false);setStatus('');setOpening(false)}
  }
  // reopen the dataset after a page reload (or from a link): #dataset=<id>
  const reopened=useRef(false)
  useEffect(()=>{
    const q=new URLSearchParams(window.location.hash.slice(1)),id=q.get('dataset')
    if(reopened.current)return
    reopened.current=true
    if(PAGES.has(q.get('page')))setPage(q.get('page'))      // straight back to the page while the dataset opens
    if(!id)return
    openDataset(id,q.get('page'))
  },[])
  const [menu,setMenu]=useState(false),[recent,setRecent]=useState(null)
  async function toggleMenu(){const next=!menu;setMenu(next);if(next){setRecent(null);api.studioDatasets().then(setRecent).catch(()=>setRecent([]))}}
  function useProcess(name){setConfig(c=>c?{...c,business:{...(c.business||{}),process_name:name}}:c);setPage('settings')}
  // the open dataset and page are kept in the address (#dataset=<id>&page=<page>): a reload comes back to the same place
  useEffect(()=>{if(!reopened.current)return;const q=new URLSearchParams();if(meta?.dataset_id)q.set('dataset',meta.dataset_id);if(page&&(meta||page==='library'))q.set('page',page);const h=q.toString();if(h!==window.location.hash.slice(1))history.replaceState(null,'',h?'#'+h:window.location.pathname)},[meta?.dataset_id,page])
  useEffect(()=>{if(results?.job)setContext(c=>({...(c||{}),...results.job}))},[results])
  async function runAnalysis(sourceMeta=meta, options=config, nextPage='insights') {
    if (!sourceMeta || !options) return false
    const request=++analysisRequestSeq.current
    setBusy(true);setStatus('Recalculating process steps and transitions…');setError('')
    try {
      const data=await api.analyze({...options,dataset_id:sourceMeta.dataset_id})
      if (request!==analysisRequestSeq.current) return false // Ignore stale results from overlapping dropdown requests.
      setResults(data);setConfig(options);setPage(nextPage)
      return true
    } catch(e){if(request===analysisRequestSeq.current)setError(e.message);return false}
    finally{if(request===analysisRequestSeq.current){setBusy(false);setStatus('')}}
  }
  async function start(files) {
    setBusy(true);setStatus('Uploading and inspecting the event files…');setError('')
    try {
      const data=await api.upload(files)
      // nothing runs yet: the user checks the column mapping and the business context first, then Run analysis
      const opts=buildOptions(data);setMeta(data);setConfig(opts);setResults(null);setContext(null);setPage('settings')
    } catch(e){setError(e.message)}finally{setBusy(false);setStatus('')}
  }
  async function refresh() {
    if(!meta)return
    setBusy(true);setStatus('Running the full analysis…');setError('')
    try {setResults(await api.refresh(meta.dataset_id))} catch(e){setError(e.message)} finally{setBusy(false);setStatus('')}
  }
  function reanalyze(overrides) {if(busy)return;const next={...config,...overrides};return runAnalysis(meta,next,'process')}
  // the map level only changes the map: rebuilt from the analysed data (a level seen before comes back at once)
  async function changeView(overrides) {
    if(busy||!meta)return
    const request=++analysisRequestSeq.current
    setBusy(true);setStatus('Switching the map level…');setError('')
    try {const data=await api.view(meta.dataset_id,overrides);if(request===analysisRequestSeq.current){setResults(data);setConfig(c=>({...c,...overrides}))}}
    catch(e){if(request===analysisRequestSeq.current)setError(e.message)}
    finally{if(request===analysisRequestSeq.current){setBusy(false);setStatus('')}}
  }
  async function reset() {++analysisRequestSeq.current;setMeta(null);setConfig(null);setResults(null);setContext(null);setPage('insights');setError('');history.replaceState(null,'',window.location.pathname)}
  const pageTitle=sidebar.find(s=>s[0]===page)?.[2] || 'Process intelligence'
  const settings=<DataSettings meta={meta} cfg={config} setCfg={setConfig} onRun={()=>runAnalysis(meta,config,page==='settings'?'insights':page)} busy={busy} context={context} onContext={setContext} firstRun={!results}/>
  return <div className="app-shell">
    <aside className="sidebar" aria-label="Primary navigation"><div className="brand"><div className="brand-mark"><GitBranch size={23}/></div><div><span>ProcessLens</span><small>PROCESS INTELLIGENCE</small></div></div>
      <div className="sidebar-workspace"><div className="sidebar-small-title">WORKSPACE</div><button type="button" className={'workspace-chip'+(menu?' open':'')} aria-expanded={menu} onClick={toggleMenu}><div className="workspace-avatar"><Database size={16}/></div><div><strong title={meta?.source_name||''}>{meta?(meta.source_name||'Local workspace'):'Local workspace'}</strong><small>{meta?(context?.process_name||'Dataset ready for analysis'):'No dataset loaded'}</small></div><ChevronDown size={14}/></button>
        {menu&&<div className="workspace-menu" role="menu">
          <div className="workspace-menu-title">DATASETS</div>
          {recent===null?<div className="workspace-menu-empty"><LoaderCircle size={14} className="spin"/> Loading…</div>:!recent.length?<div className="workspace-menu-empty">No dataset uploaded yet.</div>:
            recent.slice(0,12).map(d=><button type="button" role="menuitem" key={d.dataset_id} className={'workspace-menu-item'+(d.dataset_id===meta?.dataset_id?' current':'')} onClick={()=>{setMenu(false);if(d.dataset_id!==meta?.dataset_id){openDataset(d.dataset_id,page)}}}>
              <strong title={d.file}>{d.file}</strong><small>{d.process_name||'No process yet'} · {fmt(d.rows)} rows · {d.analysed?(d.mode==='case'?'case ID':'no case ID'):'not analysed'} · {String(d.created||'').slice(0,10)}</small></button>)}
          <div className="workspace-menu-actions"><button type="button" onClick={()=>{setMenu(false);reset()}}><Plus size={14}/> New dataset</button><button type="button" onClick={()=>{setMenu(false);setPage('library')}}><BookOpen size={14}/> Process library</button></div>
        </div>}</div>
      <nav className="sidebar-nav" aria-label="Application workspaces"><div className="sidebar-small-title">ANALYTICS WORKSPACE</div>{sidebar.map(([id,Icon,label])=><button key={id} type="button" title={label} aria-label={label} aria-current={page===id?'page':undefined} className={page===id?'active':''} disabled={!results && id!=='settings' && id!=='library'} onClick={()=>setPage(id)}><Icon size={19}/><span>{label}</span>{id==='ai'&&<i className="ai-dot"/>}</button>)}</nav>
      <div className="sidebar-bottom"><div className="local-indicator"><span/> LOCAL PROCESSING</div><p>ProcessLens Studio · approve-before-send AI<br/>React · FastAPI</p></div>
    </aside>
    <div className="main-zone"><header className="topbar"><div className="breadcrumb"><span className="topbar-app-label">Process intelligence</span><span>/</span><strong>{pageTitle}</strong></div><div className="top-actions"><div className="backend-chip" title={health?.ok===false?'The backend is not reachable':''}><span/> {health?.ok===false?'Backend offline':'Backend ready'}</div>{results && <button className="header-export" title="Internal-use JSON may contain participant identifiers, case IDs and original application names" onClick={()=>{if(window.confirm('Internal data export: this JSON may contain participant identifiers, case IDs and unmasked application or process labels. Do not share externally without approval. Continue?'))downloadJson('processlens_INTERNAL_analysis.json',results)}}><ArrowDownToLine size={16}/> Export internal JSON</button>}{meta && <button className="new-data" onClick={reset}><FileUp size={16}/> New dataset</button>}</div></header>
      <main className="content">
        {busy && <div className="progress-ribbon" role="status" aria-live="polite"><LoaderCircle size={17} className="spin"/>{status || 'Working…'}</div>}
        {error && <StatusBanner onClose={()=>setError('')}>{error}</StatusBanner>}
        {page==='library' ? <ProcessLibrary meta={meta} context={context} onUseProcess={useProcess} onOpenDataset={id=>{window.location.hash='dataset='+id;openDataset(id)}}/> : <>
        {opening && <section className="panel opening-panel" role="status"><LoaderCircle className="spin" size={20}/><div><strong>Opening the dataset…</strong><p>Its saved results load in a few seconds. The first time a large dataset is opened after an update, its results are rebuilt once, which can take a few minutes.</p></div></section>}
        {!opening && !meta && !results && <StartScreen onUpload={files=>start(files)} busy={busy}/>}
        {!opening && meta && !results && config && settings}
        {!opening && meta && results && <>
          {page==='insights' && <DataInsightsPage r={results} onNav={setPage}/>}
          {page==='process' && <ProcessPage r={results} cfg={config} busy={busy} onReanalyze={reanalyze} onView={changeView} onRefresh={refresh} onResults={setResults} meta={meta}/>}
          {page==='ai' && <AIPage r={results} meta={meta} onResults={setResults}/>}
          {page==='settings' && settings}
        </>}</>}
      </main>
    </div>
  </div>
}
export default App
