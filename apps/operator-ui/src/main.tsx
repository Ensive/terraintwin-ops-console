import { lazy, Profiler, StrictMode, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './styles.css'
const App = lazy(() =>
  import.meta.env.VITE_TERRAIN_PREVIEW === 'true' ? import('./preview/RecordedPreview') : import('./App'),
)
const client = new QueryClient({
  defaultOptions: {
    queries: { retry: 1, staleTime: 1500, refetchOnWindowFocus: false },
    mutations: { retry: false },
  },
})
declare global {
  interface Window {
    __terrainProfile?: { receiveToFrame: number[]; commits: number[] }
  }
}
const profile = new URLSearchParams(location.search).has('profile')
if (profile) window.__terrainProfile = { receiveToFrame: [], commits: [] }
const app = profile ? (
  <Profiler
    id="workspace"
    onRender={(_, __, duration) => {
      const commits = window.__terrainProfile!.commits
      commits.push(duration)
      if (commits.length > 2048) commits.shift()
    }}
  >
    <App />
  </Profiler>
) : (
  <App />
)
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <Suspense fallback={<div className="loading">Opening TerrainTwin…</div>}>{app}</Suspense>
    </QueryClientProvider>
  </StrictMode>,
)
