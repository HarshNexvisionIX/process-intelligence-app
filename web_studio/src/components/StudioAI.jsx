import React, { useEffect, useRef, useState } from 'react'
import { ArrowDownToLine, CheckCircle2, FileJson2, LoaderCircle, LockKeyhole, ServerCog, ShieldCheck, UserRound } from 'lucide-react'
import { api, downloadJson } from '../api.js'

/* Approve-before-send for the Studio screens, on this app's own AI gateway.
   1. prepare  - the backend builds the exact request (masked aggregates, never rows) and keeps it; nothing is sent
   2. review   - the exact messages and their SHA-256 are shown here
   3. approve  - a named reviewer approves THAT fingerprint
   4. generate - the backend sends only a request whose fingerprint was approved                                  */

export function useExactRequest(jobId, kind, prepare, deps = [], enabled = true) {
  const [state, setState] = useState({ loading: false, error: '', task: null, packages: [], ai: null })
  const seq = useRef(0)
  async function load() {
    const n = ++seq.current
    if (!enabled || !jobId) { setState({ loading: false, error: '', task: null, packages: [], ai: null }); return }
    setState(s => ({ ...s, loading: true, error: '' }))
    try {
      await prepare()
      const d = await api.packages(jobId, kind)
      if (n !== seq.current) return
      setState({ loading: false, error: '', task: (d.tasks || [])[0] || null, packages: d.packages || [], ai: d.ai })
    } catch (e) { if (n === seq.current) setState({ loading: false, error: e.message, task: null, packages: [], ai: null }) }
  }
  useEffect(() => { load() }, [jobId, kind, enabled, ...deps])
  return { ...state, reload: load }
}

export function ExactRequest({ req, label = 'EXACT OUTGOING REQUEST · MASKED BY THE PRIVACY GUARD · NOTHING IS SENT UNTIL YOU APPROVE', file = 'approved_request.json', className = 'json-preview', edit = null }) {
  // collapsed by default (more room on the page); editable for the readout and the step explanation (edit =
  // {jobId, kind, step, budget}): the edited JSON is masked, guarded and approved like the original
  const [index, setIndex] = useState(0)
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(null)
  const [editInfo, setEditInfo] = useState(null)
  const [editError, setEditError] = useState('')
  const [saving, setSaving] = useState(false)
  const editKey = edit ? [edit.jobId, edit.kind, edit.step, edit.budget].join('|') : ''
  useEffect(() => {
    setDraft(null); setEditError('')
    if (edit?.jobId) api.aiEditInfo(edit.jobId, edit.kind, edit.step, edit.budget).then(setEditInfo).catch(() => setEditInfo(null))
  }, [editKey, req.packages.length && req.packages[0]?.fingerprint])
  if (req.loading) return <div className="stage-loading"><LoaderCircle className="spin" size={16} /> Preparing the exact request locally…</div>
  if (!req.packages.length) return null
  const pk = req.packages[Math.min(index, req.packages.length - 1)]
  const user = pk.parts.filter(p => p.role !== 'system')
  const jsonPart = user.find(p => p.json)
  async function saveEdit(json) {
    setSaving(true); setEditError('')
    try { const info = await api.aiEdit(edit.jobId, { kind: edit.kind, step: edit.step, budget: edit.budget, json, by: reviewerName() }); setEditInfo(info); setDraft(null); await req.reload?.() }
    catch (e) { setEditError(e.message) } finally { setSaving(false) }
  }
  function saveDraft() {
    let parsed
    try { parsed = JSON.parse(draft) } catch (e) { setEditError('Not valid JSON: ' + e.message); return }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) { setEditError('The request must stay one JSON object.'); return }
    saveEdit(parsed)
  }
  return <>
    <div className="json-label json-toggle-row">
      <button type="button" className="json-toggle" aria-expanded={open} onClick={() => setOpen(o => !o)}>{open ? '▾' : '▸'} {label || 'Exact outgoing request'}{req.packages.length > 1 ? ` · REQUEST ${index + 1} OF ${req.packages.length}` : ''}</button>
      {editInfo?.edited && <span className="json-edited">Edited by {editInfo.by || 'you'}</span>}
      {editInfo?.dropped && <span className="json-edited warn">{editInfo.note}</span>}
    </div>
    {open && <>
      {draft !== null ? <>
        <textarea className={className + ' json-editor'} value={draft} spellCheck={false} onChange={e => setDraft(e.target.value)} />
        <div className="json-edit-actions">
          <button className="btn" disabled={saving} onClick={saveDraft}>{saving ? 'Saving…' : 'Save edited JSON'}</button>
          <button className="text-button" disabled={saving} onClick={() => { setDraft(null); setEditError('') }}>Cancel</button>
        </div>
        <p className="input-help">Change or delete what you do not want to send. The edited request is masked and checked again, and you approve the edited version. It is dropped automatically when the data change.</p>
      </> : <pre className={className}>{user.map(p => p.json ? JSON.stringify(p.json, null, 2) : p.text).join('\n\n')}</pre>}
      {editError && <div role="alert" className="br-export-error">{editError}</div>}
      <details className="studio-system-text"><summary>Instructions sent with it (system message)</summary>
        <pre className={className}>{pk.parts.filter(p => p.role === 'system').map(p => p.text || JSON.stringify(p.json, null, 2)).join('\n\n')}</pre></details>
    </>}
    <div className="fingerprint"><LockKeyhole size={13} /> SHA-256: <code>{String(pk.fingerprint).slice(0, 22)}…</code>{req.packages.length > 1 && <>
      <button className="text-button" disabled={index === 0} onClick={() => setIndex(i => i - 1)}>Previous</button>
      <button className="text-button" disabled={index >= req.packages.length - 1} onClick={() => setIndex(i => i + 1)}>Next</button></>}</div>
    <div className="json-edit-actions">
      <button className="text-button" onClick={() => downloadJson(file, pk.messages)}><ArrowDownToLine size={14} /> Save this JSON</button>
      {edit && jsonPart && draft === null && <button className="text-button" onClick={() => { setOpen(true); setDraft(JSON.stringify(jsonPart.json, null, 2)) }}>Edit JSON</button>}
      {edit && editInfo?.edited && draft === null && <button className="text-button" disabled={saving} onClick={() => saveEdit(null)}>Undo my edits</button>}
    </div>
  </>
}

export function ProviderStatus({ ai, compact = false }) {
  const a = ai || {}
  const providers = (a.providers || []).join(', ')
  return <div className={compact ? 'studio-provider compact' : 'studio-provider'}>
    <div className="field-label"><ServerCog size={14} /> AI provider</div>
    <div className={'studio-provider-chip ' + (a.available ? 'ok' : 'off')}><span />{a.available ? `Ready · ${providers || 'configured provider'}` : `Not available · ${a.reason || 'not configured'}`}</div>
    {!compact && <p className="input-help">Providers, models and keys are set only in the app's .env / settings file; they are never typed into these pages. Requests are sent to the first provider that accepts this data class, with automatic fallback.</p>}
  </div>
}

export function reviewerName() { try { return localStorage.getItem('pm_reviewer') || '' } catch { return '' } }
function saveName(v) { try { localStorage.setItem('pm_reviewer', v) } catch { /* private window */ } }

/** The "Approve and generate" controls. onSend() runs only after the shown request is approved by name. */
export function ApproveSend({ jobId, kind, req, consent, label, icon: Icon = CheckCircle2, onSend, disabled = false, ai, className = 'btn', stage = false }) {
  const [by, setBy] = useState(reviewerName)
  const [ok, setOk] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const t = req.task
  useEffect(() => { setOk(false) }, [t?.task_fingerprint])
  async function go() {
    setBusy(true); setError('')
    try {
      saveName(by)
      if (!t.approved) await api.approve(jobId, kind, { task: t.task, task_fingerprint: t.task_fingerprint, by: by.trim() })
      await onSend()
      await req.reload()
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  const ready = t && ok && by.trim() && !busy && !disabled && !req.loading
  return <>
    <ProviderStatus ai={ai || req.ai} compact={stage} />
    <label className="field-label" htmlFor={'approver-' + kind}><UserRound size={14} /> Approved by</label>
    <input id={'approver-' + kind} value={by} onChange={e => setBy(e.target.value)} placeholder="Your name (kept with the approval)" />
    {t?.approved && <div className="discovery-reviewed"><ShieldCheck size={17} />Approved by {t.approved_by} · {String(t.approved_at || '').slice(0, 16).replace('T', ' ')} UTC</div>}
    <label className={stage ? 'stage-consent' : 'checkbox-row'}><input type="checkbox" checked={ok} onChange={e => setOk(e.target.checked)} disabled={!t || req.loading} />
      <span>{consent}{t ? ` (${t.requests} request${t.requests > 1 ? 's' : ''}, about ${Number(t.approx_tokens || 0).toLocaleString()} tokens)` : ''}</span></label>
    <button className={className} disabled={!ready} onClick={go}>{busy ? <LoaderCircle size={17} className="spin" /> : <Icon size={17} />} {label}</button>
    {(error || req.error) && <div className={stage ? 'stage-error' : 'status-banner error'} role="alert"><span>{error || req.error}</span></div>}
  </>
}

export function NotReady({ children }) {
  return <div className="summary-note warning"><FileJson2 size={16} /><span>{children}</span></div>
}
