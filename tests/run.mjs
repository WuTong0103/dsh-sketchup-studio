// Run the offline suites in sequence. Live tests are separate:
//   node --import ./tests/stubs/register.mjs tests/ensure-live.mjs
import { spawnSync } from 'node:child_process'
import { dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const PKG = dirname(dirname(fileURLToPath(import.meta.url)))
const suites = [
  ['unit', ['--import', './tests/stubs/register.mjs', 'tests/unit.mjs']],
  ['protocol', ['tests/protocol.mjs']],
  ['tools', ['--import', './tests/stubs/register.mjs', 'tests/tools.mjs']],
  ['schema', ['--import', './tests/stubs/register.mjs', 'tests/schema.mjs']],
  ['release-meta', ['tests/release-meta.mjs']],
]

const failed = []
for (const [name, args] of suites) {
  console.log(`\n===== ${name} =====`)
  const result = spawnSync(process.execPath, args, { cwd: PKG, stdio: 'inherit' })
  if (result.status !== 0) failed.push(name)
}

if (failed.length > 0) {
  console.error(`\nFAILED: ${failed.join(', ')}`)
  process.exit(1)
}
console.log(`\nALL OFFLINE SUITES PASSED (${suites.map(([name]) => name).join(', ')})`)

