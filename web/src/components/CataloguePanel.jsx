import React, { useEffect, useState } from 'react'
import { ArrowDown, ArrowUp, CheckCircle2, Layers, Plus, Save, Send, Sparkles, Trash2 } from 'lucide-react'
import { api } from '../api.js'
import AIPackages from './AIPackages.jsx'
import { Button, StatusBanner, SummaryNote, Tag, dur, pct } from '../ui.jsx'

/** Build the process from the data (no case ID). 1) a work catalogue is built on this computer; 2) the AI designs
 *  Level 2 / 3 / 4 from the most used patterns (approve-before-send); 3) you edit the design; 4) the AI puts the
 *  next patterns into it in small batches (approve-before-send); the rest is placed locally; 5) you check the
 *  uncertain ones and apply: stages, steps and activities are approved and every screen is linked. */
export default function CataloguePanel({ job, by, setBy, onChanged }) {
  const [d, setD] = useState(null)
  const [rows, setRows] = useState([])
  const [over, setOver] = useState({})
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [k1, setK1] = useState(0)
  const [k2, setK2] = useState(0)
  const act = async (name, fn) => { setBusy(name); setErr(''); setMsg(''); try { await fn() } catch (e) { setErr(e.message) } finally { setBusy('') } }
  const load = fresh => act('load', async () => setD(await api.catalogue(job.job_id, fresh)))
  const toRows = cb => (cb?.stages || []).flatMap(st => (st.steps || []).map(sp => ({ stage: st.name, step: sp.name, definition: sp.definition || '',
    activities: (sp.activities || []).map(a => a.name).join('; '), _sp: sp, _st: st })))
  useEffect(() => { if (d?.codebook) setRows(toRows(d.codebook)) }, [d])
  const set = (i, k, v) => setRows(rs => rs.map((r, j) => j === i ? { ...r, [k]: v } : r))
  const move = (i, dlt) => setRows(rs => { const n = [...rs]; const j = i + dlt; if (j < 0 || j >= n.length) return rs; [n[i], n[j]] = [n[j], n[i]]; return n })
  const toCodebook = () => {
    const stages = []
    for (const r of rows.filter(r => r.step.trim())) {
      let st = stages.at(-1)
      if (!st || st.name !== r.stage.trim()) { st = { name: r.stage.trim() || 'Process', definition: r._st?.name === r.stage ? (r._st.definition || '') : '', steps: [] }; stages.push(st) }
      const old = r._sp?.name === r.step ? r._sp : null
      const names = r.activities.split(';').map(s => s.trim()).filter(Boolean)
      const oldActs = Object.fromEntries((r._sp?.activities || []).map(a => [a.name, a]))
      st.steps.push({ name: r.step.trim(), definition: r.definition, clues: old?.clues || r._sp?.clues || { apps: [], words: [] },
        activities: names.map(n => ({ name: n, definition: oldActs[n]?.definition || '' })) })
    }
    return { stages }
  }
  const saveDesign = () => act('save', async () => { try { localStorage.setItem('pm_reviewer', by) } catch { /* ignore */ }
    await api.catalogueCodebook(job.job_id, { codebook: toCodebook(), by }); setMsg('Design saved. Prepare the next requests (step 4) so they use it.'); setD(await api.catalogue(job.job_id)) })
  const prep1 = () => act('p1', async () => { const r = await api.catalogueDesignPrepare(job.job_id); setMsg(`Prepared ${r.prepared} request. Nothing was sent: review and approve it below.`); setK1(k => k + 1) })
  const send1 = () => act('s1', async () => { const r = await api.catalogueDesignGenerate(job.job_id); setMsg(`The AI designed ${r.steps} steps in ${r.stages} stages. Check and edit them below.`); setK1(k => k + 1); setD(await api.catalogue(job.job_id)) })
  const prep2 = () => act('p2', async () => { const r = await api.catalogueClassifyPrepare(job.job_id); setMsg(`Prepared ${r.prepared} request(s). Nothing was sent: review and approve them below.`); setK2(k => k + 1) })
  const send2 = () => act('s2', async () => { const r = await api.catalogueClassifyGenerate(job.job_id); setMsg(`The AI placed ${r.patterns} more patterns.${r.failed?.length ? ' Not answered: ' + r.failed.join(' · ') : ''}`); setK2(k => k + 1); setD(await api.catalogue(job.job_id)) })
  const apply = () => act('apply', async () => { try { localStorage.setItem('pm_reviewer', by) } catch { /* ignore */ }
    const r = await api.catalogueApply(job.job_id, { by, overrides: over })
    setMsg(`Applied: ${r.steps} steps in ${r.stages} stages with their Level 4 activities; ${r.screen_links.toLocaleString()} screens linked. ${pct(r.not_linked_share, 1)} of the time is not linked.`)
    await onChanged() })

  if (!d) return <div className="ai-steps-box">
    <div className="button-row"><Button variant="outline" onClick={() => load(false)} loading={busy === 'load'}><Layers size={15} /> Build the work catalogue</Button></div>
    <p className="input-help">Lists every kind of work in the data (application + screen + action, with hours and what it is used with), here on this computer; nothing is sent. Then the AI designs the stages, steps and Level 4 activities from it, after you approve each request.</p>
    {err && <StatusBanner onClose={() => setErr('')}>{err}</StatusBanner>}
  </div>

  const steps = d.codebook ? (d.codebook.stages || []).flatMap(s => (s.steps || []).map(x => x.name)) : []
  const pv = d.preview
  return <div className="discover-box">
    <div className="discover-head">
      <b>Work catalogue: {d.patterns.toLocaleString()} kinds of work, {dur(d.hours)}</b>
      <span>{pct(d.vague_share)} of the time is in vague windows (only the application's name): they take the step of the work around them.</span>
    </div>

    <h4 className="step-title">1 · The AI designs the process (Level 2 → 3 → 4)</h4>
    <p className="input-help">One request: {d.design_request.patterns} kinds of work (the most used and the most telling, {pct(d.design_request.share_of_hours)} of the hours){d.design_request.more_actions ? `, ${d.design_request.more_actions} more actions by name with their counts` : ''}, the data overview, how the rows were filtered and your documents, all masked; about {d.design_request.approx_tokens.toLocaleString()} tokens.</p>
    <div className="button-row">
      <Button variant="outline" onClick={prep1} loading={busy === 'p1'}><Sparkles size={15} /> Prepare</Button>
      <a className="text-button" href="#cat-design">Review and approve it below</a>
      <Button variant="outline" onClick={send1} loading={busy === 's1'}><Send size={15} /> Send: design the process</Button>
    </div>
    <div id="cat-design"><AIPackages jobId={job.job_id} kind="catalogue_design" refreshKey={k1} compact /></div>

    {d.codebook && <>
      <h4 className="step-title">2 · Check and edit the design</h4>
      <SummaryNote>{d.codebook_by ? `Edited by ${d.codebook_by}.` : `Designed by the AI (${d.design?.model || 'model'}).`} One row per step, in business order. Level 4 activities: separated by “;”.</SummaryNote>
      <div className="table-wrap discover-table"><table><thead><tr><th>#</th><th>Stage (Level 2)</th><th>Step (Level 3)</th><th>What the step is for</th><th>Activities (Level 4)</th><th /></tr></thead><tbody>
        {rows.map((r, i) => <tr key={i}><td>{i + 1}</td>
          {['stage', 'step', 'definition', 'activities'].map(k => <td key={k}><input value={r[k] || ''} onChange={e => set(i, k, e.target.value)} /></td>)}
          <td className="row-actions"><button className="icon-button" onClick={() => move(i, -1)} disabled={i === 0} aria-label="Move up"><ArrowUp size={15} /></button>
            <button className="icon-button" onClick={() => move(i, 1)} disabled={i === rows.length - 1} aria-label="Move down"><ArrowDown size={15} /></button>
            <button className="icon-button" onClick={() => setRows(rs => rs.filter((_, j) => j !== i))} aria-label="Remove"><Trash2 size={15} /></button></td></tr>)}
      </tbody></table></div>
      <div className="button-row">
        <Button variant="outline" onClick={() => setRows(rs => [...rs, { stage: rs.at(-1)?.stage || '', step: '', definition: '', activities: '' }])}><Plus size={15} /> Add step</Button>
        <input className="inline-input" value={by} onChange={e => setBy(e.target.value)} placeholder="Your name" />
        <Button variant="outline" onClick={saveDesign} loading={busy === 'save'} disabled={!by.trim()}><Save size={15} /> Save the design</Button>
      </div>

      <h4 className="step-title">3 · The AI places the next kinds of work in the design</h4>
      <p className="input-help">{d.classify_request?.requests ? `${d.classify_request.requests} small request(s), ${d.classify_request.patterns} kinds of work, at most about ${d.classify_request.approx_tokens.toLocaleString()} tokens each (fits every provider). Optional: without it they are placed locally.` : 'Nothing left to send: every large kind of work is placed.'}</p>
      {d.classify_request?.requests > 0 && <div className="button-row">
        <Button variant="outline" onClick={prep2} loading={busy === 'p2'}><Sparkles size={15} /> Prepare</Button>
        <a className="text-button" href="#cat-classify">Review and approve below</a>
        <Button variant="outline" onClick={send2} loading={busy === 's2'}><Send size={15} /> Send</Button>
      </div>}
      <div id="cat-classify"><AIPackages jobId={job.job_id} kind="catalogue_classify" refreshKey={k2} compact /></div>

      {pv && <>
        <h4 className="step-title">4 · What applying gives</h4>
        <div className="table-wrap"><table><thead><tr><th>Step</th><th>Time</th><th>Share</th></tr></thead><tbody>
          {pv.steps.map(s => <tr key={s.step}><td>{s.step}</td><td>{dur(s.hours)}</td><td>{pct(s.share, 1)}</td></tr>)}</tbody></table></div>
        <p className="input-help">How the time was decided: {Object.entries(pv.by_how).map(([k, v]) => `${k === 'ai' ? 'by the AI' : k === 'local' ? 'placed locally' : k} ${pct(v)}`).join(' · ')}. Not linked: {pct(pv.not_linked_share, 1)}.</p>
        {pv.review.length > 0 && <>
          <SummaryNote warn>Check these: the largest kinds of work placed with low confidence. Change the step where it is wrong.</SummaryNote>
          <div className="table-wrap discover-table"><table><thead><tr><th>Application</th><th>Screen</th><th>Action</th><th>Time</th><th>Step</th></tr></thead><tbody>
            {pv.review.map(r => { const o = over[r.id]; const cur = o ? (o.other ? '__other' : o.step) : (r.other_work ? '__other' : r.step || '')
              return <tr key={r.id}><td>{r.app}</td><td>{r.screen}</td><td>{r.action}</td><td>{dur(r.hours)}</td>
                <td><select value={cur || ''} onChange={e => setOver(v => ({ ...v, [r.id]: e.target.value === '__other' ? { other: true } : { step: e.target.value || null } }))}>
                  <option value="">(not linked)</option>{steps.map(s => <option key={s} value={s}>{s}</option>)}<option value="__other">Other work</option></select>
                  {!o && <Tag tone="warning">{Math.round(100 * r.confidence)}%</Tag>}</td></tr> })}</tbody></table></div>
        </>}
      </>}

      <h4 className="step-title">5 · Use this design</h4>
      <div className="button-row">
        <input className="inline-input" value={by} onChange={e => setBy(e.target.value)} placeholder="Approved by (your name)" />
        <Button onClick={apply} loading={busy === 'apply'} disabled={!by.trim()}><CheckCircle2 size={15} /> Use these stages, steps and activities</Button>
        <Button variant="outline" onClick={() => load(true)} loading={busy === 'load'}>Rebuild the catalogue</Button>
      </div>
    </>}
    {msg && <SummaryNote>{msg}</SummaryNote>}
    {err && <StatusBanner onClose={() => setErr('')}>{err}</StatusBanner>}
  </div>
}
