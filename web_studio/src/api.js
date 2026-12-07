// ProcessLens Studio: the v2.13 screens on this app's own backend.
// /api/studio/* = the Studio's analysis object; /api/jobs/* = the app's existing approve-before-send AI work.
async function request(path, options = {}) {
  let response
  try { response = await fetch(path, options) }
  catch { throw new Error('The ProcessLens backend is not reachable. Start it with run.ps1 (or python -m app) and reload this page.') }
  let data
  try { data = await response.json() } catch { data = {} }
  if (!response.ok) {
    const detail = data.detail
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail || 'Request failed'))
  }
  return data
}
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) })
const S = '/api/studio', J = id => '/api/jobs/' + encodeURIComponent(id)
export const api = {
  health: () => request(S + '/health'),
  upload: files => {
    const body = new FormData()
    for (const file of files) body.append('files', file)
    return request(S + '/upload', { method: 'POST', body })
  },
  dataset: id => request(S + '/datasets/' + encodeURIComponent(id)),
  analyze: data => request(S + '/analyze', json('POST', data)),
  view: (id, data) => request(S + '/view/' + encodeURIComponent(id), json('POST', data)),
  analysis: id => request(S + '/analysis/' + encodeURIComponent(id)),
  refresh: id => request(S + '/refresh/' + encodeURIComponent(id), json('POST')),
  remove: id => request(J(id), { method: 'DELETE' }),
  // approve-before-send (the app's own gateway): prepare -> review the exact request -> approve with a name -> generate
  packages: (id, kind) => request(J(id) + '/ai/' + kind),
  approve: (id, kind, body) => request(J(id) + '/ai/' + kind + '/approve', json('POST', body)),
  mapPrepare: (id, body) => request(J(id) + '/ai-map/prepare', json('POST', body)),
  mapGenerate: (id, body) => request(J(id) + '/ai-map/generate', json('POST', body)),
  mapSaved: (id, scope, budget) => request(J(id) + `/ai-map?scope=${encodeURIComponent(scope)}&budget=${encodeURIComponent(budget)}`),
  stage: (id, step, budget) => request(J(id) + `/stage-ai?step=${encodeURIComponent(step)}&budget=${encodeURIComponent(budget)}`),
  stagePrepare: (id, body) => request(J(id) + '/stage-ai/prepare', json('POST', body)),
  stageGenerate: (id, body) => request(J(id) + '/stage-ai/generate', json('POST', body)),
  readout: id => request(J(id) + '/readout'),
  readoutPrepare: id => request(J(id) + '/readout/prepare', json('POST')),
  readoutGenerate: id => request(J(id) + '/readout/generate', json('POST')),
  catalogue: id => request(J(id) + '/catalogue'),
  designPrepare: id => request(J(id) + '/catalogue/design/prepare', json('POST')),
  designGenerate: id => request(J(id) + '/catalogue/design/generate', json('POST')),
  codebook: (id, body) => request(J(id) + '/catalogue/codebook', { ...json('PUT', body) }),
  classifyPrepare: id => request(J(id) + '/catalogue/classify/prepare', json('POST')),
  classifyGenerate: id => request(J(id) + '/catalogue/classify/generate', json('POST')),
  catalogueApply: (id, body) => request(J(id) + '/catalogue/apply', json('POST', body)),
  runStart: id => request(J(id) + '/run', json('POST', { use_ai: false })),
  runStatus: id => request(J(id) + '/run'),
  ncMap: (id, level = 'step', step = '') => request(J(id) + '/map?level=' + level + (step ? '&step=' + encodeURIComponent(step) : '')),
  addDescription: async (id, text) => {
    const body = new FormData()
    body.append('files', new Blob([text], { type: 'text/plain' }), 'process_description.txt')
    body.append('kind', 'sop')
    return request(J(id) + '/documents', { method: 'POST', body })
  },
  readoutPdf: id => { window.open(J(id) + '/readout.pdf', '_blank', 'noopener') },
  readoutHtml: id => { window.open(J(id) + '/readout.html', '_blank', 'noopener') },
  aiEdit: (id, data) => request(J(id) + '/ai/edit', json('POST', data)),
  aiEditInfo: (id, kind, step, budget) => request(J(id) + `/ai/edit?kind=${encodeURIComponent(kind)}` + (step ? `&step=${encodeURIComponent(step)}` : '') + (budget ? `&budget=${encodeURIComponent(budget)}` : '')),
}
export function downloadJson(name, value) {
  const blob = new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' })
  downloadBlob(name, blob)
}
export function downloadCsv(name, rows) {
  if (!rows || !rows.length) return
  const cols = Array.from(new Set(rows.flatMap(x => Object.keys(x))))
  const cell = v => '"' + String(v ?? '').replaceAll('"', '""') + '"'
  const content = [cols.map(cell).join(','), ...rows.map(row => cols.map(k => cell(row[k])).join(','))].join('\r\n')
  downloadBlob(name, new Blob([content], { type: 'text/csv;charset=utf-8' }))
}
function downloadBlob(name, blob) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url; anchor.download = name; anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 3000)
}
api.context = (id, body) => fetch('/api/studio/context/' + encodeURIComponent(id), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  .then(async r => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'Request failed'); return d })
api.addDocuments = async (id, files) => {
  const out = { added: [], messages: [] }
  for (const f of files) {           // one kind per file: interview transcripts vs process documents
    const body = new FormData()
    body.append('files', f)
    body.append('kind', /\.(vtt|srt)$/i.test(f.name) ? 'transcript' : 'sop')
    const r = await fetch('/api/jobs/' + encodeURIComponent(id) + '/documents', { method: 'POST', body })
    const d = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'Could not add the documents')
    out.added.push(...(d.added || [])); out.messages.push(...(d.messages || []))
  }
  return out
}
api.saveIntended = (id, body) => fetch('/api/studio/intended/' + encodeURIComponent(id), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  .then(async r => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'Could not save the intended order'); return d })
api.readoutScope = (id, scope) => fetch('/api/jobs/' + encodeURIComponent(id) + '/readout/scope', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scope }) })
  .then(async r => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'Could not change the scope'); return d })
api.options = id => fetch('/api/studio/options/' + encodeURIComponent(id)).then(async r => { if (!r.ok) throw new Error('no options'); return r.json() })
api.processes = () => fetch('/api/processes').then(r => r.ok ? r.json() : [])
api.studioDatasets = () => fetch('/api/studio/datasets').then(r => r.ok ? r.json() : [])
const _j = async r => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'Request failed'); return d }
api.libraryList = () => fetch('/api/studio/processes').then(_j)
api.libraryProcess = key => fetch('/api/studio/processes/' + encodeURIComponent(key)).then(_j)
api.libraryCreate = name => fetch('/api/studio/processes', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) }).then(_j)
api.libraryDocuments = (key, files) => { const b = new FormData(); for (const f of files) b.append('files', f); return fetch('/api/studio/processes/' + encodeURIComponent(key) + '/documents', { method: 'POST', body: b }).then(_j) }
api.description = id => fetch('/api/studio/description/' + encodeURIComponent(id)).then(_j)
api.saveDescription = (id, text) => fetch('/api/studio/description/' + encodeURIComponent(id), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) }).then(_j)
api.processRecords = key => fetch('/api/processes/' + encodeURIComponent(key) + '/records').then(_j)
api.contextGet = id => fetch('/api/studio/context/' + encodeURIComponent(id)).then(_j)
api.stepPanel = (id, step) => fetch('/api/jobs/' + encodeURIComponent(id) + '/stage?step=' + encodeURIComponent(step)).then(_j)
