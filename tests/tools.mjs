// Tool-level test: exercises the real tool implementations that do not need a
// live SketchUp (pipeline runner + workspace guards + fast failures).
//
//   node --import ./tests/stubs/register.mjs tests/tools.mjs
import assert from 'node:assert/strict'
import { dirname, join, resolve } from 'node:path'
import { mkdtemp, rm, symlink, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const PKG = dirname(HERE)

const CONFIG = {
  sketchupExecutable: '',
  templatePath: '',
  pluginsDirectory: '',
  host: '127.0.0.1',
  port: 47399,
  timeoutMs: 5000,
  launchTimeoutMs: 5000,
  maxOutputChars: 20000,
  restrictToWorkspace: true,
  autoInstallExtension: true,
  registerSkill: true,
  pythonExecutable: '',
  pipelineTimeoutMs: 120000,
  displayUnit: 2,
}

const plugin = await import(`../index.js?tools=${Date.now()}`)
const tools = new Map()
plugin.apply({
  tools: { register(tool) { tools.set(tool.name, tool) } },
  skills: { register() {} },
}, CONFIG)

const exec = { agent: { session: { header: { cwd: PKG } } } }

// ---- su_pipeline: list ------------------------------------------------------
const list = await tools.get('su_pipeline').execute({ action: 'list' }, exec)
assert.equal(list.action, 'list')
assert.ok(list.python, 'a python interpreter must be discovered')
assert.ok(Object.keys(list.entries).length >= 10)
assert.ok(list.pipelineRoot.endsWith('pipeline'))

// ---- su_pipeline: run an offline script -------------------------------------
const probe = await tools.get('su_pipeline').execute({
  action: 'run',
  script: 'tools/cad/dxf_probe.py',
  args: ['pipeline/examples/drawings/sample_plan.dxf'],
}, exec)
assert.equal(probe.exitCode, 0, `dxf_probe failed: ${probe.stderr}`)
assert.match(probe.stdout, /DXF 探查/u)
assert.equal(probe.timedOut, false)

// ---- su_pipeline: refuses escapes -------------------------------------------
await assert.rejects(
  () => tools.get('su_pipeline').execute({ action: 'run', script: '../index.js' }, exec),
  /relative path|escape/u,
)

// ---- workspace guard --------------------------------------------------------
await assert.rejects(
  () => tools.get('su_save').execute({ output_path: 'C:/Windows/evil.skp' }, exec),
  /workspace/u,
)
await assert.rejects(
  () => tools.get('su_capture').execute({ output_path: 'C:/Windows/evil.png' }, exec),
  /workspace/u,
)
await assert.rejects(
  () => tools.get('su_save').execute({ output_path: '\\\\server\\share\\evil.skp' }, exec),
  /workspace/u,
)

// ---- workspace guard: real paths, existing ancestors, links, failures ------
const { canonicalizeForGuard, resolveWorkspacePath } = plugin.internals
const resolvesTo = async (rel) => resolve(await resolveWorkspacePath(rel, exec, CONFIG))
assert.equal(await resolvesTo('.dsh-test-newdir/nested/out.skp'), resolve(PKG, '.dsh-test-newdir', 'nested', 'out.skp'))
assert.equal(resolve(await canonicalizeForGuard(join(PKG, '.dsh-test-newdir', 'nested', 'out.skp'))), resolve(PKG, '.dsh-test-newdir', 'nested', 'out.skp'))
await assert.rejects(() => tools.get('su_save').execute({ output_path: 'index.js/child.skp' }, exec), /workspace/u)

// Guard failures must deny (no lexical fallback, no "workspace missing -> allow").
await assert.rejects(() => canonicalizeForGuard(join(PKG, 'bad\0name')), /workspace/u)
await assert.rejects(() => resolveWorkspacePath('bad\0name.png', exec, CONFIG), /workspace/u)
await assert.rejects(() => resolveWorkspacePath('../outside.png', exec, CONFIG), /workspace/u)
await assert.rejects(
  () => resolveWorkspacePath('x.png', { agent: { session: { header: { cwd: join(tmpdir(), 'dsh-no-such-workspace-xyz') } } } }, CONFIG),
  /workspace/u,
)

// The DSH host tools never expose allow_outside (even if passed as an extra field).
const outside = await mkdtemp(join(tmpdir(), 'dsh-outside-'))
assert.ok(outside.toLowerCase() !== PKG.toLowerCase())
await assert.rejects(() => tools.get('su_save').execute({ output_path: join(outside, 'evil.skp'), allow_outside: true }, exec), /workspace/u)

const link = join(PKG, '.dsh-test-workspace-link')
try {
  await rm(link, { recursive: true, force: true })
  try {
    await symlink(outside, link, 'junction')
    // Junction (directory) escape: existing file, not-yet-created file, nested new dir.
    await assert.rejects(() => tools.get('su_capture').execute({ output_path: '.dsh-test-workspace-link/evil.png' }, exec), /workspace/u)
    await assert.rejects(() => resolveWorkspacePath('.dsh-test-workspace-link/new-dir/evil.skp', exec, CONFIG), /workspace/u)
    await writeFile(join(outside, 'secret.txt'), 'outside')
    await assert.rejects(() => tools.get('su_import').execute({ path: '.dsh-test-workspace-link/secret.txt' }, exec), /workspace/u)
    // Broken junction (target deleted) is a dangling link: must deny, not treat as a new file.
    await rm(outside, { recursive: true, force: true })
    await assert.rejects(() => resolveWorkspacePath('.dsh-test-workspace-link/evil.png', exec, CONFIG), /workspace/u)
  } catch (error) {
    if (error?.code !== 'EPERM' && error?.code !== 'EACCES') throw error
    console.log(`SKIP junction fixture (symlink not permitted on this host: ${error.code})`)
  }
} finally {
  await rm(link, { recursive: true, force: true })
  await rm(outside, { recursive: true, force: true })
}

// File symlink: created only when the OS grants symlink privilege; otherwise SKIP
// explicitly (junction coverage above still runs, and Ruby live tests cover junctions).
const outside2 = await mkdtemp(join(tmpdir(), 'dsh-outside-link-'))
const fileLink = join(PKG, '.dsh-test-dangling-link.png')
try {
  await rm(fileLink, { force: true })
  try {
    await symlink(join(outside2, 'missing-target.png'), fileLink, 'file')
    await assert.rejects(() => tools.get('su_capture').execute({ output_path: '.dsh-test-dangling-link.png' }, exec), /workspace/u)
    console.log('file symlink fixture: tested')
  } catch (error) {
    if (error?.code !== 'EPERM' && error?.code !== 'EACCES') throw error
    console.log(`SKIP file-symlink fixture (symlink not permitted on this host: ${error.code})`)
  }
} finally {
  await rm(fileLink, { force: true })
  await rm(outside2, { recursive: true, force: true })
}

// ---- argument validation ----------------------------------------------------
await assert.rejects(
  () => tools.get('su_measure').execute({ from: 'nope', to: [0, 0, 0] }, exec),
  /from\/to/u,
)
await assert.rejects(
  () => tools.get('su_entities').execute({ action: 'erase', all: true }, exec),
  /confirm/u,
)

// ---- bridge down: status reports it instead of throwing ---------------------
const started = Date.now()
const status = await tools.get('su_status').execute({}, exec)
assert.equal(status.available, false)
assert.match(status.hint, /su_ensure|not running|restart/u)
assert.ok(Date.now() - started < 5000, 'su_status must fail fast when no bridge answers')

console.log(JSON.stringify({
  ok: true,
  pipelinePython: list.python,
  dxfProbeMs: probe.durationMs,
  checkedTools: ['su_pipeline', 'su_save', 'su_capture', 'su_measure', 'su_entities', 'su_status'],
}, null, 2))

