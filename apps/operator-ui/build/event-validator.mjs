import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import Ajv2020 from 'ajv/dist/2020.js'
import standalone from 'ajv/dist/standalone/index.js'
import addFormats from 'ajv-formats'

// Generate a normal module so both Vite (including Web Workers) and the esbuild
// benchmark bundle the exact same validator and Ajv's own Unicode/format helpers.
export function eventValidatorAlias() {
  const schema = JSON.parse(readFileSync(new URL('../../../services/api/contracts/event.json', import.meta.url), 'utf8'))
  const ajv = new Ajv2020({ code: { source: true }, strict: false })
  addFormats(ajv, ['date-time'])
  const path = fileURLToPath(new URL('../node_modules/.cache/terraintwin/event-check.cjs', import.meta.url))
  mkdirSync(dirname(path), { recursive: true })
  const temporary = path + '.' + process.pid
  writeFileSync(temporary, standalone(ajv, ajv.compile(schema)))
  renameSync(temporary, path)
  return { 'virtual:event-check': path }
}
