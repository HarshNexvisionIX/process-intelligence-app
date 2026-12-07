/** Process Map controls shared by the UI and dependency-free regression tests. */
export const CASE_VIEWS = Object.freeze([
  { value: 'level1', label: 'Level 1 · high-level process', requires: ['level1'] },
  { value: 'level2', label: 'Level 2 · process stages', requires: ['level2'] },
  { value: 'level3', label: 'Level 3 · detailed steps', requires: ['level3'] },
  { value: 'level3 + activity', label: 'Level 3 + activity alias', requires: ['level3'] },
  { value: 'activity', label: 'Activity alias only', requires: [] },
])
export const NAVIGATION_VIEWS = Object.freeze([
  { value: 'heuristic business stage', label: 'Inferred business stage' },
  { value: 'application', label: 'Application' },
  { value: 'application + activity', label: 'Application + activity alias' },
])

export function mapViewField(mode) {
  return mode === 'case' ? 'case_granularity' : 'navigation_view'
}

export function mapViewOptions(mode, hierarchy = {}) {
  return (mode === 'case' ? CASE_VIEWS : NAVIGATION_VIEWS).map(view => ({
    ...view,
    disabled: Boolean(view.requires?.some(level => (hierarchy[level]?.populated_events ?? 0) === 0)),
  }))
}

export function mapSelectionWarning(mode, selected, hierarchy = {}) {
  if (mode !== 'case') return ''
  const view = CASE_VIEWS.find(item => item.value === selected)
  if (!view?.requires?.length) return ''
  const unpopulated = view.requires.filter(level => (hierarchy[level]?.populated_events ?? 0) === 0)
  if (unpopulated.length) {
    const names = unpopulated.map(level => 'Level ' + level.slice(-1)).join(' and ')
    return `${names} has no populated values for case-linked events. This view cannot add detail beyond the available hierarchy. Check the column mapping in Data & Settings, or choose Activity alias only.`
  }
  const partial = view.requires.filter(level => (hierarchy[level]?.coverage_pct ?? 100) < 100)
  if (partial.length) {
    return `Some case-linked events have missing ${partial.map(level => 'Level ' + level.slice(-1)).join(' / ')} values. The graph may group those events at an earlier stage.`
  }
  return ''
}

/** Key forces React Flow to remount and recenter if stages change. */
export function graphIdentity(datasetId, mode, view, nodes = [], edges = []) {
  const stageSignature = nodes.slice(0, 18).map(node => `${node.stage}:${node.events}`).join('|')
  const edgeSignature = edges.slice(0, 60).map(edge => `${edge.source}>${edge.target}:${edge.count}`).join('|')
  return JSON.stringify([datasetId, mode, view, stageSignature, edgeSignature])
}

/** Prefer the deepest stage when long hierarchy prefixes otherwise hide Level 3. */
export function shortStageLabel(label, maxLength = 72) {
  const full = String(label ?? '')
  if (full.length <= maxLength) return full
  const pieces = full.split(' / ')
  const tail = pieces.slice(-2).join(' / ')
  if (tail.length < maxLength - 3) return `… / ${tail}`
  return `…${tail.slice(-(maxLength - 1))}`
}

/** Make selected business level the prominent label, while preserving the
 * complete hierarchy as a hover title and stage ID (no accidental merging).
 */
export function businessStageLabel(full,view='level2') {
  const value=String(full??'')
  if (view==='activity'||view==='level1') return value
  const parts=value.split(' / ')
  if (view==='level3 + activity') {
    return parts.at(-1) || value
  }
  return parts.at(-1) || value
}
