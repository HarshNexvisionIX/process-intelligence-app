import React, { useEffect, useRef, useState } from 'react'
import { ArrowDownToLine, BookOpen, CheckCircle2, FileUp, FolderOpen, Layers3, LoaderCircle, Plus, Workflow } from 'lucide-react'
import { api } from '../api.js'

const fmt = (n, d = 0) => Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: d })
const day = s => String(s || '').slice(0, 10)

/* The process library in the Studio look: every process, its stages and steps, its documents and the datasets
   analysed with it; create a new process and add documents. Steps are approved on the Process Map page
   (AI discovery, approved by name) or come from the documents. */
export default function ProcessLibrary({ meta, context, onUseProcess, onOpenDataset }) {
  const [list, setList] = useState(null)
  const [sel, setSel] = useState(null)
  const [detail, setDetail] = useState(null)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(''), [error, setError] = useState(''), [note, setNote] = useState('')
  const fileRef = useRef(null)
  const load = async (pick) => {
    try { const l = await api.libraryList(); setList(l); const k = pick || sel || l[0]?.key; if (k) { setSel(k); setDetail(await api.libraryProcess(k)) } else setDetail(null) }
    catch (e) { setError(e.message) }
  }
  useEffect(() => { load() }, [])
  async function choose(k) { setSel(k); setDetail(null); setNote(''); try { setDetail(await api.libraryProcess(k)) } catch (e) { setError(e.message) } }
  async function create() {
    setBusy('create'); setError(''); setNote('')
    try { const p = await api.libraryCreate(name.trim()); setName(''); setNote(`Process “${p.name}” created. Add its documents below, or use it for a dataset.`); await load(p.key) }
    catch (e) { setError(e.message) } finally { setBusy('') }
  }
  async function addDocs(files) {
    if (!files.length || !sel) return
    setBusy('docs'); setError(''); setNote('')
    try { const r = await api.libraryDocuments(sel, files); setDetail(r.process); setNote((r.messages || []).join(' ') || `${r.added.length} document(s) added.`); load(sel) }
    catch (e) { setError(e.message) } finally { setBusy(''); if (fileRef.current) fileRef.current.value = '' }
  }
  const canUse = meta && !(context?.context_done)
  return <>
    <div className="workspace-header"><div className="workspace-kicker">04 / PROCESS LIBRARY</div><h1>Process library</h1><p>Every process you analyse: its approved stages and steps, its documents and the datasets analysed with it. Create a new process here, or by typing a new name in Data & Settings → Business context.</p></div>
    {error && <div className="status-banner error"><span>{error}</span><button onClick={() => setError('')}>×</button></div>}
    {note && <div className="summary-note"><CheckCircle2 size={16} /><span>{note}</span></div>}
    <div className="two-panels wide-left">
      <section className="panel">
        <div className="panel-head"><div><h3>Processes</h3><p>Select a process to see its steps, documents and datasets</p></div></div>
        {!list ? <div className="stage-loading"><LoaderCircle className="spin" size={16} /> Loading…</div> : !list.length ? <div className="no-data"><BookOpen size={29} /><p>No process yet. Create the first one on the right.</p></div> :
          <div className="table-wrap"><table><thead><tr><th>Process</th><th>Stages</th><th>Steps</th><th>Documents</th><th>Datasets</th><th>Status</th></tr></thead><tbody>
            {list.map(p => <tr key={p.key} className={'library-row' + (p.key === sel ? ' selected' : '')} onClick={() => choose(p.key)}>
              <td className="library-name"><strong>{p.name}</strong></td><td>{fmt(p.stages)}</td><td>{fmt(p.steps)}</td><td>{fmt(p.documents)}</td><td>{fmt(p.analyses)}</td><td><span className={'tag ' + (/confirm|approved/i.test(p.status) && !/not confirmed/i.test(p.status) ? 'positive' : 'warning')}>{p.status}</span></td></tr>)}
          </tbody></table></div>}
      </section>
      <section className="panel">
        <div className="panel-head"><div><h3>New process</h3><p>An empty process: its steps come from documents, or from AI discovery on a dataset that you approve</p></div></div>
        <label className="field-label" htmlFor="new-process-name">Process name</label>
        <input id="new-process-name" value={name} onChange={e => setName(e.target.value)} placeholder="E.g. Vendor master onboarding" onKeyDown={e => { if (e.key === 'Enter' && name.trim()) create() }} />
        <p className="input-help">Names that differ only in case or spacing are the same process.</p>
        <button className="btn" disabled={!name.trim() || busy === 'create'} onClick={create}>{busy === 'create' ? <LoaderCircle size={16} className="spin" /> : <Plus size={16} />} Create process</button>
      </section>
    </div>
    {sel && detail && <>
      <section className="panel">
        <div className="panel-head"><div><h3>{detail.name}</h3><p>{detail.status} · {fmt(detail.stages)} stages · {fmt(detail.steps)} steps · {fmt(detail.documents)} documents · {fmt(detail.analyses)} datasets</p></div>
          <div style={{ display: 'flex', gap: 14, alignItems: 'center' }}>
            {canUse && <button className="btn outline" onClick={() => onUseProcess(detail.name)}><CheckCircle2 size={15} /> Use for the current dataset</button>}
            <a className="text-button" href={`/api/processes/${encodeURIComponent(detail.key)}/bundle.zip`}><ArrowDownToLine size={14} /> Download records (ZIP)</a>
          </div></div>
        {detail.stage_list?.length ? <div className="library-stages">{detail.stage_list.map((st, i) => <div className="library-stage" key={i}>
          <div className="library-stage-head"><Layers3 size={15} /> <span>Stage {i + 1}</span> <strong>{st.name}</strong></div>
          <ol>{(st.steps || []).map((sp, j) => <li key={j}><strong>{sp.name}</strong>{sp.description && <p>{sp.description}</p>}{sp.activities?.length > 0 && <small>Level 4: {sp.activities.join(', ')}</small>}</li>)}</ol>
        </div>)}</div>
          : <div className="summary-note warning"><Workflow size={16} /><span>No approved stages and steps yet. Open a dataset of this process and use Process Map → AI discovery (approve the proposed steps by name), or add documents below.</span></div>}
      </section>
      <div className="two-panels">
        <section className="panel">
          <div className="panel-head"><div><h3>Documents</h3><p>SOPs, process descriptions, interview transcripts. Used (masked) by AI discovery; they also confirm the Business context.</p></div></div>
          {detail.document_list?.length ? <div className="table-wrap"><table><thead><tr><th>Document</th><th>Kind</th><th>Status</th><th>Added</th></tr></thead><tbody>
            {detail.document_list.map(d => <tr key={d.id}><td>{d.title}</td><td>{d.kind}</td><td><span className={'tag ' + (d.status === 'active' ? 'positive' : 'neutral')}>{d.status}</span></td><td>{day(d.added)}</td></tr>)}</tbody></table></div>
            : <div className="no-data"><FileUp size={26} /><p>No documents yet.</p></div>}
          <input ref={fileRef} type="file" multiple hidden accept=".docx,.pdf,.txt,.md,.vtt,.srt" onChange={e => addDocs(Array.from(e.target.files || []))} />
          <button className="btn outline" style={{ marginTop: 14 }} disabled={busy === 'docs'} onClick={() => fileRef.current?.click()}>{busy === 'docs' ? <LoaderCircle size={16} className="spin" /> : <FileUp size={16} />} Add documents</button>
        </section>
        <section className="panel">
          <div className="panel-head"><div><h3>Datasets of this process</h3><p>Every file analysed with this process</p></div></div>
          {detail.analysis_list?.length ? <div className="table-wrap library-datasets"><table><thead><tr><th>File</th><th>Mode</th><th>Rows</th><th>Added</th><th></th></tr></thead><tbody>
            {detail.analysis_list.map(a => <tr key={a.dataset_id}><td title={a.file}>{a.file}</td><td>{a.mode === 'case' ? 'Case ID' : a.mode === 'nocase' ? 'No case ID' : '—'}</td><td>{fmt(a.rows)}</td><td>{day(a.created)}</td>
              <td>{a.studio ? <button className="text-button" onClick={() => onOpenDataset(a.dataset_id)}><FolderOpen size={14} /> Open</button> : <a className="text-button" href="/classic" title="Imported in the earlier pages">Earlier pages</a>}</td></tr>)}</tbody></table></div>
            : <div className="no-data"><FolderOpen size={26} /><p>No dataset analysed with this process yet.</p></div>}
        </section>
      </div>
    </>}
  </>
}
