import { create } from 'zustand'
export type Page = 'live' | 'plan' | 'library' | 'replay' | 'diagnostics'
function readUrl() {
  const match = location.pathname.match(/^\/missions\/([^/]+)(?:\/findings\/([^/]+))?/)
  const params = new URLSearchParams(location.search),
    tab = params.get('view')
  return {
    runId: params.get('run'),
    missionId: match?.[1] ?? null,
    findingId: match?.[2] ?? null,
    page: (['plan', 'library', 'replay', 'diagnostics'].includes(tab ?? '') ? tab : 'live') as Page,
  }
}
export const useOperator = create<
  ReturnType<typeof readUrl> & {
    selected: string
    view: 'map' | 'split' | 'scene'
  }
>(() => ({ ...readUrl(), selected: 'uav-01', view: 'map' }))
window.addEventListener('popstate', () => useOperator.setState(readUrl()))
export function navigate(change: Partial<ReturnType<typeof readUrl>>, replace = false) {
  const { missionId, findingId, page, runId } = Object.assign({}, useOperator.getState(), change)
  const params = new URLSearchParams()
  if (page !== 'live') params.set('view', page)
  if (runId) params.set('run', runId)
  const url =
    (missionId ? '/missions/' + encodeURIComponent(missionId) : '/') +
    (findingId ? '/findings/' + encodeURIComponent(findingId) : '') +
    (params.size ? '?' + params.toString() : '')
  if (location.pathname + location.search !== url)
    window.history[replace ? 'replaceState' : 'pushState']({}, '', url)
  useOperator.setState({ missionId, findingId, page, runId })
}
