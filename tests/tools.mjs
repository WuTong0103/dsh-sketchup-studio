// Tool-level test: exercises the real tool implementations that do not need a
// live SketchUp (pipeline runner + workspace guards + fast failures).
//
//   node --import ./tests/stubs/register.mjs tests/tools.mjs
import assert from 'node:assert/strict'
import { dirname, join } from 'node:path'
import { mkdtemp, rm, symlink } from 'node:fs/promises'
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

// Symlink escapes must be rejected even when the lexical path is inside the
// workspace. Skip only when the host OS refuses creating symlinks.
const outside = await mkdtemp(join(tmpdir(), 'dsh-outside-'))
const link = join(PKG, '.dsh-test-workspace-link')
try {
  await rm(link, { recursive: true, force: true })
  try {
    await symlink(outside, link, 'junction')
    await assert.rejects(
      () => tools.get('su_save').execute({ output_path: '.dsh-test-workspace-link/evil.skp' }, exec),
      /workspace/u,
    )
  } catch (error) {
    if (error?.code !== 'EPERM' && error?.code !== 'EACCES' && !/workspace/u.test(String(error))) throw error
  }
} finally {
  await rm(link, { recursive: true, force: true })
  await rm(outside, { recursive: true, force: true })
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

