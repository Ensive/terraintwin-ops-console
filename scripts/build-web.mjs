import { spawnSync } from 'node:child_process'

// Vercel may label its first deployment "production". Its only deliverable is the recorded preview.
const project = process.env.VERCEL_PROJECT_NAME
if (project && project !== 'terraintwin-pr-previews') {
  throw new Error('This build belongs to terraintwin-pr-previews. Deploy the live console with Compose.')
}
const result = spawnSync('npm', ['--prefix', 'apps/operator-ui', 'run', 'build'], {
  stdio: 'inherit',
  env: {
    ...process.env,
    VITE_TERRAIN_PREVIEW: 'true',
  },
})
if (result.error) throw result.error
process.exitCode = result.status ?? 1
