// Unit test: module shape, tool registration, skill registration, pure helpers.
//
// 跑法（peer 包由 loader hook 映射到 tests/stubs，不写插件目录）：
//   node --import ./tests/stubs/register.mjs tests/unit.mjs
import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import { disableLegacyExtension, ensureExtension, readBridgeConfig, writeBridgeConfig } from '../lib/sketchup-extension.js'

const HERE = dirname(fileURLToPath(import.meta.url))
const PKG = dirname(HERE)

// Bridge credentials are generated once and preserved when workspace/port
// settings are updated. Use an isolated temp directory (never the user's config).
const bridgeConfigDir = await mkdtemp(join(tmpdir(), 'dsh-bridge-config-'))
try {
  await writeBridgeConfig({ port: 47321, workspace: PKG, dataDirectory: bridgeConfigDir })
  const firstConfig = readBridgeConfig(bridgeConfigDir)
  assert.match(firstConfig.token, /^[a-f0-9]{64}$/u)
  await writeBridgeConfig({ port: 47322, workspace: PKG, dataDirectory: bridgeConfigDir })
  const secondConfig = readBridgeConfig(bridgeConfigDir)
  assert.equal(secondConfig.token, firstConfig.token, 'bridge token must survive config updates')
  assert.equal(secondConfig.port, 47322)
} finally {
  await rm(bridgeConfigDir, { recursive: true, force: true })
}

const EXPECTED_TOOLS = [
  'su_status',
  'su_install_extension',
  'su_ensure',
  'su_run',
  'su_eval',
  'su_save',
  'su_capture',
  'su_stop',
  'su_history',
  'su_measure',
  'su_focus',
  'su_entities',
  'su_import',
  'su_export',
  'su_preflight',
  'su_pipeline',
  'su_camera',
  'su_texture',
  'su_views',
  'su_undo',
  'su_redo',
]

const CONFIG = {
  sketchupExecutable: 'C:\\Program Files\\SketchUp\\SketchUp 2026\\SketchUp\\SketchUp.exe',
  templatePath: '',
  pluginsDirectory: '',
  host: '127.0.0.1',
  port: 47321,
  timeoutMs: 180000,
  launchTimeoutMs: 240000,
  maxOutputChars: 20000,
  restrictToWorkspace: true,
  autoInstallExtension: true,
  registerSkill: true,
  pythonExecutable: '',
  pipelineTimeoutMs: 600000,
  displayUnit: 2,
}

const plugin = await import(`../index.js?unit=${Date.now()}`)

assert.equal(plugin.name, 'su-studio')
assert.deepEqual(plugin.inject, ['tools', 'skills'])
assert.equal(typeof plugin.apply, 'function')
assert.equal(typeof plugin.Config, 'object')

// DSH's tool-parameter DSL only supports a small subset of JSON Schema
// (learned the hard way: `minimum` made the whole bundle fail to activate with
// "parameters.timeout_ms.minimum is not supported by the value schema DSL").
const UNSUPPORTED_PARAM_KEYWORDS = [
  'minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum',
  'multipleOf', 'pattern', 'minLength', 'maxLength', 'format', 'minItems', 'maxItems',
]
function walkParameterSchema(schema, path) {
  if (!schema || typeof schema !== 'object') return
  for (const [key, value] of Object.entries(schema)) {
    assert.ok(
      !UNSUPPORTED_PARAM_KEYWORDS.includes(key),
      `${path}: parameter keyword "${key}" is not supported by the DSH value schema DSL`,
    )
    if (key === 'properties' && value && typeof value === 'object') {
      for (const [name, nested] of Object.entries(value)) walkParameterSchema(nested, `${path}.${name}`)
    }
    if (key === 'items') walkParameterSchema(value, `${path}[]`)
  }
}
const tools = []
const skills = []
const ctx = {
  tools: { register(tool) { tools.push(tool) } },
  skills: { register(skill) { skills.push(skill) } },
}
plugin.apply(ctx, CONFIG)

assert.deepEqual(tools.map((tool) => tool.name), EXPECTED_TOOLS, 'registered tool names')
for (const tool of tools) {
  assert.equal(tool.__isTool, true)
  assert.equal(typeof tool.execute, 'function', `${tool.name} executes`)
  assert.equal(typeof tool.parameters, 'object', `${tool.name} has parameters`)
  assert.equal(typeof tool.output.render, 'function', `${tool.name} has renderer`)
  assert.equal(tool.output.schema.type, 'object', `${tool.name} output schema`)
  assert.equal(tool.output.schema.additionalProperties, false, `${tool.name} output schema is closed`)
  const parts = tool.output.render({}, { ok: true })
  assert.ok(Array.isArray(parts), `${tool.name} render returns content parts`)
  assert.equal(parts[0].type, 'text')
  assert.deepEqual(JSON.parse(parts[0].text), { ok: true })
}

assert.equal(skills.length, 2, 'two bundled skills')
assert.deepEqual(skills.map((skill) => skill.name).sort(), ['sketchup-drawings', 'sketchup-modeling'])
for (const skill of skills) {
  assert.equal(skill.provider, 'dsh-sketchup-studio')
  assert.equal(skill.source, 'bundled')
  assert.ok(skill.description.length > 40, `${skill.name} has a real description`)
  assert.equal(skill.resourceBase.kind, 'directory')
}
const modeling = skills.find((skill) => skill.name === 'sketchup-modeling')
assert.ok(modeling.content.includes('su_kit'))
assert.ok(modeling.content.includes('su_parts'))
const drawings = skills.find((skill) => skill.name === 'sketchup-drawings')
assert.ok(drawings.content.includes('plan JSON'))

// pure path helpers
const { isWithin, sessionWorkspace, extensionState, candidatePythonExecutables, PIPELINE_ENTRYPOINTS } = plugin.internals

// 输出净化：undefined / NaN / Infinity / BigInt 必须变成可序列化的值，
// 否则 DSH 会以 "value is not lossless JSON" 判整次工具调用失败（真实会话里出现过 6 次）。
const sanitized = plugin.internals.sanitizeJson({
  keep: 'text',
  missing: undefined,
  nan: Number.NaN,
  inf: Number.POSITIVE_INFINITY,
  big: 10n,
  nested: { list: [1, undefined, Number.NEGATIVE_INFINITY] },
})
assert.deepEqual(sanitized, {
  keep: 'text',
  nan: null,
  inf: null,
  big: '10',
  nested: { list: [1, null, null] },
})
const ws = resolve('C:\\test-workspace')
assert.equal(isWithin(ws, resolve(ws, 'nested', 'file.skp')), true)
assert.equal(isWithin(ws, resolve(ws, '..', 'outside.skp')), false)
assert.equal(sessionWorkspace({ agent: { session: { header: { cwd: ws } } } }), ws)

// extension metadata (no install side effects)
const ext = await extensionState({ pluginsDirectory: resolve('C:\\definitely-missing-plugins-dir') })
assert.equal(ext.bundledVersion, plugin.internals.PACKAGE_VERSION)
assert.equal(ext.installedVersion, null)
assert.equal(ext.upToDate, false)

// pipeline manifest points at real files inside this checkout
assert.ok(Object.keys(PIPELINE_ENTRYPOINTS).length >= 10)
for (const relativePath of Object.keys(PIPELINE_ENTRYPOINTS)) {
  assert.ok(existsSync(join(plugin.internals.PIPELINE_ROOT, relativePath)), `missing pipeline script ${relativePath}`)
}
const python = candidatePythonExecutables(CONFIG)
assert.ok(python.length > 0, 'some python candidate is proposed')

// bundled extension files exist
for (const relativePath of [
  'sketchup/dsh_su_studio.rb',
  'sketchup/dsh_su_studio/main.rb',
  'sketchup/dsh_su_studio/server.rb',
  'sketchup/dsh_su_studio/ops.rb',
  'sketchup/dsh_su_studio/su_kit.rb',
  'sketchup/dsh_su_studio/su_parts.rb',
  'sketchup/dsh_su_studio/VERSION',
]) {
  assert.ok(existsSync(join(PKG, relativePath)), `missing bundled file ${relativePath}`)
}

// content-hash based extension updates: same VERSION but changed files must
// reinstall (VERSION-only comparison missed this during development).
{
  const sandbox = join(PKG, '.test-extension')
  await rm(sandbox, { recursive: true, force: true })
  const pkg = join(sandbox, 'pkg')
  const plugins = join(sandbox, 'plugins')
  const extDir = join(pkg, 'sketchup', 'dsh_su_studio')
  await mkdir(extDir, { recursive: true })
  await writeFile(join(extDir, 'VERSION'), '9.9.9\n', 'utf8')
  await writeFile(join(extDir, 'main.rb'), "# v1\n", 'utf8')
  await writeFile(join(pkg, 'sketchup', 'dsh_su_studio.rb'), "# loader\n", 'utf8')

  const first = await ensureExtension(pkg, { pluginsDirectory: plugins })
  assert.equal(first.installed, true, 'first install copies files')
  const second = await ensureExtension(pkg, { pluginsDirectory: plugins })
  assert.equal(second.installed, false, 'unchanged tree is not reinstalled')
  await writeFile(join(extDir, 'main.rb'), "# v2 — changed without version bump\n", 'utf8')
  const third = await ensureExtension(pkg, { pluginsDirectory: plugins })
  assert.equal(third.installed, true, 'content change triggers reinstall even with same VERSION')
  assert.equal(third.contentChanged, true)
  await rm(sandbox, { recursive: true, force: true })
}

// legacy dsh-su loader is disabled (renamed, not deleted) instead of running a
// second bridge on port 47311 forever.
{
  const sandbox = join(PKG, '.test-legacy')
  await rm(sandbox, { recursive: true, force: true })
  await mkdir(sandbox, { recursive: true })
  const loader = join(sandbox, 'dsh_su_bridge.rb')
  await writeFile(loader, '# old loader\n', 'utf8')
  const result = await disableLegacyExtension(sandbox)
  assert.equal(result.disabled, true)
  assert.equal(existsSync(loader), false)
  assert.equal(existsSync(`${loader}.disabled-by-studio`), true)
  const again = await disableLegacyExtension(sandbox)
  assert.equal(again.disabled, false, 'second call is a no-op')
  await rm(sandbox, { recursive: true, force: true })
}

// test stubs must never live inside the plugin directory (they would shadow the
// real peer packages when DSH loads this plugin).
assert.equal(existsSync(join(PKG, 'node_modules')), false, 'plugin node_modules must stay absent')

console.log(JSON.stringify({
  ok: true,
  plugin: plugin.name,
  version: plugin.internals.PACKAGE_VERSION,
  tools: tools.map((tool) => tool.name),
  skills: skills.map((skill) => skill.name),
  pipelineEntries: Object.keys(PIPELINE_ENTRYPOINTS).length,
  python,
}, null, 2))




