// Live workspace-guard regression (SketchUp 2026 + Ruby 3.2.2 required).
//
// Exercises BOTH entry points:
//   • DSH host tools (su_capture/su_save/su_export/su_import/su_run) — restricted
//     to the DSH session workspace;
//   • the raw local bridge (SuBridgeClient) — Ruby-side guard, independent of
//     the Node guard, with an explicit boolean allow_outside opt-out.
//
// Run after `su_ensure`:
//   node --import ./tests/stubs/register.mjs tests/live-path-guard.mjs
//
// A fresh SketchUp session is NOT required, but the DAE import followed by the
// preview edges below also exercises the preview-rollback regression fixed in
// ops.rb (raw bridge + host import path).
// The test writes only to its own scratch dirs (inside the workspace and one
// temp directory outside it) and removes the outside one. The active document
// is saved to the scratch dir inside the package at the end; that gitignored
// dir is intentionally left behind (SketchUp keeps the model open) and can be
// removed after SketchUp is stopped.
import assert from 'node:assert/strict'
import { mkdir, mkdtemp, readFile, rm, symlink, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { SuBridgeClient } from '../lib/su-bridge.js'

const HERE = dirname(fileURLToPath(import.meta.url))
const PKG = dirname(HERE)
const WORK = join(PKG, `.live-path-guard-work-${process.pid}-${Date.now()}`)
const PORT = Number(process.env.DSH_STUDIO_PORT || 47321)
const bridgeConfig = JSON.parse(
  await readFile(join(process.env.LOCALAPPDATA, 'dsh-su-studio', 'config.json'), 'utf8'),
)
const client = new SuBridgeClient({
  host: process.env.DSH_STUDIO_HOST || '127.0.0.1',
  port: PORT,
  token: bridgeConfig.token,
  timeoutMs: 180000,
})

await rm(WORK, { recursive: true, force: true })
await mkdir(WORK, { recursive: true })
const ping = await client.ping(5000)
assert.ok(ping?.pong === true, 'SketchUp bridge must be reachable (run su_ensure first)')

const plugin = await import(`../index.js?livePathGuard=${Date.now()}`)
const CONFIG = {
  sketchupExecutable: '',
  templatePath: '',
  pluginsDirectory: '',
  host: '127.0.0.1',
  port: PORT,
  timeoutMs: 180000,
  launchTimeoutMs: 60000,
  maxOutputChars: 20000,
  restrictToWorkspace: true,
  autoInstallExtension: false,
  registerSkill: false,
  pythonExecutable: '',
  pipelineTimeoutMs: 300000,
  displayUnit: 2,
  backupKeep: 40,
}
const tools = new Map()
plugin.apply({ tools: { register: (tool) => tools.set(tool.name, tool) }, skills: { register() {} } }, CONFIG)
const exec = { agent: { session: { header: { cwd: WORK } } } }
const call = (name, args) => tools.get(name).execute(args, exec)
const rejectsOutside = (promise) => assert.rejects(promise, (error) => error?.code === 'outside_workspace' || /outside_workspace/u.test(String(error)))
const rejectsHost = (promise) => assert.rejects(promise, /workspace/u)

const outside = await mkdtemp(join(tmpdir(), 'dsh-pathguard-outside-'))
assert.ok(!outside.toLowerCase().startsWith(PKG.toLowerCase()), 'outside fixture must not be in the package/workspace')
const rubyWorkspace = typeof bridgeConfig.workspace === 'string' && bridgeConfig.workspace.trim() !== ''
  ? bridgeConfig.workspace.replaceAll('/', '\\').toLowerCase().replace(/\\+$/u, '')
  : ''
assert.ok(rubyWorkspace, 'bridge config must provide a workspace')
assert.ok(outside.toLowerCase() !== rubyWorkspace && !outside.toLowerCase().startsWith(rubyWorkspace + '\\'), 'outside fixture must not be in the Ruby workspace')
await writeFile(join(outside, 'secret.txt'), 'outside-secret', 'utf8')
const link = join(WORK, 'junction_out')
await symlink(outside, link, 'junction')
const skipped = []

// ---- Ruby bridge: raw direct requests --------------------------------------
const directTask = join(WORK, 'direct-task.rb')
await writeFile(directTask, "$dsh_result = { ok: true, from: 'direct' }\n", 'utf8')

await rejectsOutside(client.call('shot', { path: join(outside, 'evil.png'), width: 320, height: 240 }))
await rejectsOutside(client.call('shot', { path: join(outside, 'new-dir', 'evil.png'), width: 320, height: 240 }))
await rejectsOutside(client.call('shot', { path: join(link, 'junction-evil.png'), width: 320, height: 240 }))
await rejectsOutside(client.call('shot', { path: join(link, 'new-dir', 'evil.png'), width: 320, height: 240 }))
await rejectsOutside(client.call('save', { path: join(outside, 'evil.skp'), overwrite: true }))
await rejectsOutside(client.call('save', { path: join(link, 'evil.skp'), overwrite: true }))
await rejectsOutside(client.call('export', { path: join(outside, 'evil.dae') }))
await rejectsOutside(client.call('export', { path: join(link, 'new-dir', 'evil.dae') }))
await rejectsOutside(client.call('import', { path: join(outside, 'secret.txt') }))
await rejectsOutside(client.call('import', { path: join(link, 'secret.txt') }))
await rejectsOutside(client.call('open', { path: join(outside, 'secret.txt') }))
await rejectsOutside(client.call('run', { script: join(outside, 'evil.rb'), backup: false }))

// No directory/file may have been created outside before the guard rejected it.
const fs = await import('node:fs/promises')
for (const rel of ['evil.png', 'evil.skp', 'evil.dae', 'new-dir']) {
  await assert.rejects(fs.access(join(outside, rel)), 'rejected call must not create outside artefacts')
}
assert.equal((await fs.readdir(outside)).join('|'), 'secret.txt', 'outside dir must only contain the fixture file')

// allow_outside must be a real boolean true; strings/numbers do not bypass.
await rejectsOutside(client.call('shot', { path: join(outside, 'allow-string.png'), width: 320, height: 240, allow_outside: 'true' }))
await rejectsOutside(client.call('shot', { path: join(outside, 'allow-number.png'), width: 320, height: 240, allow_outside: 1 }))
const allowed = await client.call('shot', { path: join(outside, 'allow-true.png'), width: 320, height: 240, allow_outside: true })
assert.equal(allowed.ok, true)
assert.ok((await fs.stat(join(outside, 'allow-true.png'))).size > 1000, 'explicit allow_outside=true writes the PNG')
await rejectsOutside(client.call('export', { path: join(outside, 'allow-string.dae'), allow_outside: 'true' }))
const allowedExport = await client.call('export', { path: join(outside, 'allow-true.dae'), allow_outside: true }, { timeoutMs: 180000 })
assert.equal(allowedExport.result.exported, true)
assert.ok((await fs.stat(join(outside, 'allow-true.dae'))).size > 1000, 'explicit allow_outside=true exports the DAE')

// Positive in-workspace direct operations: shot, export, import, run, save.
// Importing a DAE and then running preview/eval is covered here too: the
// preview rollback bug that used to crash SketchUp after DAE import is fixed
// in ops.rb (preview now aborts the operation instead of calling Sketchup.undo).
const shotOk = await client.call('shot', { path: join(WORK, 'direct-ok.png'), width: 320, height: 240 })
assert.equal(shotOk.ok, true)
assert.ok((await fs.stat(join(WORK, 'direct-ok.png'))).size > 1000)
const exported = await client.call('export', { path: join(WORK, 'direct-out.dae') }, { timeoutMs: 180000 })
assert.equal(exported.result.exported, true)
assert.ok((await fs.stat(join(WORK, 'direct-out.dae'))).size > 1000)
const imported = await client.call('import', { path: join(WORK, 'direct-out.dae') }, { timeoutMs: 180000 })
assert.equal(imported.result.imported, true)
const ran = await client.call('run', { script: directTask, backup: false }, { timeoutMs: 60000 })
assert.equal(ran.result.result.ok, true)
const saved = await client.call('save', { path: join(WORK, 'direct-saved.skp'), overwrite: true }, { timeoutMs: 180000 })
assert.equal(saved.result.saved, true)
assert.ok((await fs.stat(join(WORK, 'direct-saved.skp'))).size > 1000)

// ---- DSH host tools ---------------------------------------------------------
await rejectsHost(call('su_capture', { output_path: join(outside, 'host-evil.png') }))
await rejectsHost(call('su_capture', { output_path: join(link, 'host-junction.png') }))
await rejectsHost(call('su_save', { output_path: join(outside, 'host-evil.skp') }))
await rejectsHost(call('su_save', { output_path: join(outside, 'host-extra.skp'), allow_outside: true }))
await rejectsHost(call('su_export', { path: join(outside, 'host-evil.dae') }))
await rejectsHost(call('su_import', { path: join(outside, 'secret.txt') }))
await rejectsHost(call('su_import', { path: 'junction_out/secret.txt' }))
await rejectsHost(call('su_run', { script: join(outside, 'evil.rb'), backup: false }))

const hostShot = await call('su_capture', { output_path: 'host-shot.png', width: 320, height: 240 })
assert.ok(hostShot.bytes > 1000)
assert.ok((await fs.stat(join(WORK, 'host-shot.png'))).size > 1000)
const hostExport = await call('su_export', { path: 'host-export.dae' })
assert.equal(hostExport.exported, true)
assert.ok((await fs.stat(join(WORK, 'host-export.dae'))).size > 1000)
const hostImport = await call('su_import', { path: 'direct-out.dae' })
assert.equal(hostImport.imported, true)
const hostRun = await call('su_run', { script: directTask, backup: false })
assert.equal(hostRun.result.ok, true)

// Ruby guard API edge cases (executed in the real SketchUp Ruby 3.2.2 process).
const workspaceDisplay = String(bridgeConfig.workspace).replaceAll('\\', '/').replace(/\/+$/u, '')
const nulPath = WORK.replaceAll('\\', '/') + '/bad' + String.fromCharCode(0) + 'x'
const siblingTrap = workspaceDisplay + '-sibling-trap/secret.txt'
const edges = await call('su_eval', {
  code: `ops = DSH::SuStudio::Ops
$dsh_result = {
  'nil' => ops.inside_workspace?(nil),
  'empty' => ops.inside_workspace?(''),
  'nul' => ops.inside_workspace?(${JSON.stringify(nulPath)}),
  'sibling_prefix' => ops.inside_workspace?(${JSON.stringify(siblingTrap)}),
  'junction' => ops.inside_workspace?(${JSON.stringify(link + '/x.png')}),
  'allow_true' => ops.allow_outside?({'allow_outside' => true}),
  'allow_string' => ops.allow_outside?({'allow_outside' => 'true'}),
  'allow_int' => ops.allow_outside?({'allow_outside' => 1})
}`,
  preview: true,
})
assert.deepEqual(edges.result, {
  nil: false, empty: false, nul: false, sibling_prefix: false, junction: false,
  allow_true: true, allow_string: false, allow_int: false,
})

// ---- dangling junction (target removed) ------------------------------------
const brokenTarget = join(outside, 'broken-target')
await mkdir(brokenTarget)
const brokenLink = join(WORK, 'broken-junction')
await symlink(brokenTarget, brokenLink, 'junction')
await rm(brokenTarget, { recursive: true, force: true })
await rejectsOutside(client.call('shot', { path: join(brokenLink, 'evil.png'), width: 320, height: 240 }))
await rejectsHost(call('su_capture', { output_path: 'broken-junction/evil.png' }))
await assert.rejects(fs.access(join(outside, 'evil.png')))

// ---- optional symlink tests (need SeCreateSymbolicLinkPrivilege) -----------
for (const [label, type, target, name] of [
  ['file symlink', 'file', join(outside, 'missing-target.png'), 'dangling-file-link.png'],
  ['directory symlink', 'dir', outside, 'dir-symlink'],
]) {
  const p = join(WORK, name)
  try {
    await symlink(target, p, type)
    await rejectsOutside(client.call('shot', { path: join(p, 'evil.png'), width: 320, height: 240 }))
    await rejectsHost(call('su_capture', { output_path: `${name}/evil.png` }))
    console.log(`${label} fixture: tested`)
  } catch (error) {
    if (error?.code === 'EPERM' || error?.code === 'EACCES') {
      skipped.push(label)
      console.log(`SKIP ${label} fixture (symlink creation not permitted: ${error.code})`)
    } else throw error
  }
}

// Host save last (it changes the active document path to a scratch file).
const hostSaved = await call('su_save', { output_path: 'host-saved.skp' })
assert.equal(hostSaved.saved, true)
assert.ok((await fs.stat(join(WORK, 'host-saved.skp'))).size > 1000)

await rm(outside, { recursive: true, force: true })
// The active document is now saved to host-saved.skp inside WORK and SketchUp
// keeps it open. Do NOT delete WORK here: deleting a directory that contains
// the live model unsettles SketchUp. Leave the scratch dir (gitignored) and
// report its path; it can be removed after SketchUp is stopped.
const keptActiveModelDir = WORK

console.log(JSON.stringify({
  ok: true,
  direct: { shot: true, save: true, export: true, import: true, run: true, allowOutsideTrue: true, allowOutsideNonBooleanRejected: true },
  host: { capture: true, save: true, export: true, import: true, run: true, allowOutsideIgnored: true },
  junction: true,
  danglingJunction: true,
  rubyGuardEdges: true,
  skipped,
  keptActiveModelDir,
}, null, 2))
