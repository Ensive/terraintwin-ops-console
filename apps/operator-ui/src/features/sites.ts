import { localData } from './api'
import type { Site } from './models'

const trail = {
  site_id: 'trail',
  scenario: 'gnss_degradation',
  briefing: 'Which sections are accessible after the storm? Compare erosion at two trail checkpoints.',
}
export const templates = [
  {
    name: 'Riverside Bridge',
    site_id: 'riverside-bridge',
    terrain_version: 'riverside-v1',
    scenario: 'nominal',
    briefing: 'Inspect the fictional bridge deck, approaches and monitoring station.',
  },
  { ...trail, name: 'Post-storm recreational trail · v2', terrain_version: 'trail-v2' },
  {
    name: 'Rural drainage culvert',
    site_id: 'culvert',
    terrain_version: 'culvert-v1',
    scenario: 'link_loss',
    briefing: 'Does debris obscure the inlet after rain? Compare inlet and outlet evidence.',
  },
  { ...trail, name: 'Post-storm recreational trail · v1', terrain_version: 'trail-v1' },
]

function prefix(id: string, version: string) {
  if (!templates.some((t) => t.site_id === id && t.terrain_version === version)) {
    throw new Error('Unregistered pack')
  }
  return version === 'riverside-v1' ? '' : id + '/' + version + '/'
}

export function siteAsset(site: Pick<Site, 'id' | 'version'>, file: string) {
  return prefix(site.id, site.version) + file
}

export async function loadSite(id: string, version: string, hashes?: Record<string, string>) {
  try {
    const base = prefix(id, version)
    if (hashes) {
      // Validate the actual served bytes, including SPA fallbacks for missing files.
      // The map and scene can reuse the immutable assets from the browser cache.
      await Promise.all(
        ['site.json', 'heightmap.json', 'terrain.jpg'].map(async (file) => {
          const bytes = hashes[file].match(/../g)!.map((hex) => parseInt(hex, 16))
          const integrity = 'sha256-' + btoa(String.fromCharCode(...bytes))
          const response = await fetch('/site/' + base + file, { integrity })
          if (!response.ok) throw new Error('Site asset unavailable')
          await response.arrayBuffer()
        }),
      )
    }
    const spec = await localData<Site>(base + 'site.json')
    if (spec.id !== id || spec.version !== version) throw new Error('Site mismatch')
    return spec
  } catch {
    throw new Error('Site pack ' + id + ' / ' + version + ' unavailable. Restore that exact pack and retry.')
  }
}
