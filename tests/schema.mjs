// Schema conformance test: every tool's *actual* return object must match its
// declared output schema (top-level keys, required fields, primitive types).
//
// 为什么需要它：DSH 对工具输出做 `additionalProperties: false` 校验，多一个字段
// 整次调用就 INVALID_TOOL_OUTPUT。这条在真机上已经咬过一次（su_stop 多带 quit），
// 而离线单测用假 defineTool，不做校验，所以必须在"声明 vs 返回"这一层单独钉住。
//
//   node --import ./tests/stubs/register.mjs tests/schema.mjs
//
// 桥是假的（本进程 TCP server，按 cmd 返回固定形状），不碰 SketchUp。
import assert from 'node:assert/strict'
import net from 'node:net'
import { mkdir, rm, writeFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const PKG = dirname(HERE)
const ROOT = join(PKG, '.schema-workspace')
const WORKSPACE = join(ROOT, 'work')
const PLUGINS = join(ROOT, 'plugins')
const LOCAL = join(ROOT, 'local')

await rm(ROOT, { recursive: true, force: true })
await mkdir(WORKSPACE, { recursive: true })
await mkdir(PLUGINS, { recursive: true })
await mkdir(LOCAL, { recursive: true })

// 插件写 config 时用 %LOCALAPPDATA%，指到临时目录，别覆盖真实配置。
process.env.LOCALAPPDATA = LOCAL
process.env.APPDATA = join(ROOT, 'appdata')

// ---- fake bridge ------------------------------------------------------------
const seen = []
let closed = false

const reply = (request) => {
  const workspace = WORKSPACE.replace(/\\/gu, '/')
  switch (request.cmd) {
    case 'ping':
      return { pong: true, version: 'test', port: server.address()?.port, pid: 1, has_model: true, model_title: 'test', units: 'mm', workspace, actions: [] }
    case 'info':
      return {
        has_model: true,
        version: 'test',
        model: { title: 'test', path: '', modified: false, length_unit: 2, entities_total: 0, materials: 0, tags: 0, bounds_m: null },
        counts: { top_level: 0, groups: 0, components: 0, faces: 0, edges: 0, definitions: 0 },
        entities: [],
        model_bbox: { min_mm: [0, 0, 0], max_mm: [1000, 1000, 1000], size_mm: [1000, 1000, 1000] },
      }
    case 'setup':
      return { length_unit: 2, ok: true, model: { title: 'test', bounds_m: null } }
    case 'reset':
      return { entities_total: 0 }
    case 'run':
      return { script: request.script, elapsed_ms: 1, result: {}, changed: true, counts_after: { entities: 1 }, output: '' }
    case 'eval':
      return { ms: 1, changed: true, counts_after: { entities: 1 }, result: null, output: '', preview: Boolean(request.preview), preview_undo: null }
    case 'save':
      return { saved: true, path: request.path, bytes: 1, title: 'test' }
    case 'capture':
      return { path: request.path, written: true, bytes: 1, width: request.width, height: request.height }
    case 'history':
      return { available_methods: { 'Sketchup.undo': true }, counts: { entities: 0 }, model_modified: false, note: 'test' }
    case 'undo':
      return { undone: 1, requested: 1, delta: { entities: 1 }, counts_after: { entities: 0 }, api: 'test' }
    case 'redo':
      return { redone: 1, requested: 1, delta: { entities: 1 } }
    case 'measure':
      return { distance_mm: 1, delta_mm: [1, 0, 0], from_mm: request.from, to_mm: request.to }
    case 'focus':
      return { focused: 'all', bbox_mm: { min_mm: [0, 0, 0], max_mm: [1, 1, 1], size_mm: [1, 1, 1] } }
    case 'select':
      return { selected: request.ids ?? [], missing: [], count: (request.ids ?? []).length }
    case 'erase':
      return { erased: 1, ids: request.ids ?? [], delta: { entities: 1 } }
    case 'import':
      return { imported: true, path: request.path, entities_after: 1, new_top_level: [] }
    case 'export':
      return { exported: true, path: request.path, bytes: 1 }
    case 'camera':
      return {
        action: request.mode ?? 'get',
        name: request.name ?? null,
        camera: { eye_mm: [0, 0, 0], target_mm: [0, 0, 1], up: [0, 0, 1], perspective: true, fov: 55, ortho_height_mm: null },
      }
    case 'texture':
      return { action: request.mode ?? 'list', faces: [], total: 0, note: 'test' }
    case 'quit':
      return { quitting: true }
    default:
      return { echo: request.cmd }
  }
}

const server = net.createServer((socket) => {
  let buffer = ''
  socket.setEncoding('utf8')
  socket.on('data', (chunk) => {
    buffer += chunk
    let index
    while ((index = buffer.indexOf('\n')) >= 0) {
      const line = buffer.slice(0, index)
      buffer = buffer.slice(index + 1)
      if (!line.trim()) continue
      const request = JSON.parse(line)
      seen.push(request.cmd)
      const payload = reply(request)
      if (!closed) socket.write(`${JSON.stringify({ id: request.id, ok: true, result: payload })}\n`)
      if (request.cmd === 'quit') {
        closed = true
        setTimeout(() => server.close(), 30)
      }
    }
  })
})

await new Promise((resolve, reject) => {
  server.once('error', reject)
  server.listen(0, '127.0.0.1', resolve)
})
const port = server.address().port

// ---- plugin -----------------------------------------------------------------
const plugin = await import(`../index.js?schema=${Date.now()}`)
const CONFIG = {
  sketchupExecutable: '',
  templatePath: '',
  pluginsDirectory: PLUGINS,
  host: '127.0.0.1',
  port,
  timeoutMs: 4000,
  launchTimeoutMs: 4000,
  maxOutputChars: 20000,
  restrictToWorkspace: true,
  autoInstallExtension: false,
  registerSkill: true,
  pythonExecutable: '',
  pipelineTimeoutMs: 60000,
  displayUnit: 2,
}
const tools = new Map()
plugin.apply({ tools: { register(tool) { tools.set(tool.name, tool) } }, skills: { register() {} } }, CONFIG)
const exec = { agent: { session: { header: { cwd: WORKSPACE } } } }

// workspace fixtures
await writeFile(join(WORKSPACE, 'task.rb'), '$dsh_result = { ok: true }\n', 'utf8')
await writeFile(join(WORKSPACE, 'input.skp'), 'not really a skp', 'utf8')
await writeFile(join(WORKSPACE, 'existing.dae'), 'old', 'utf8')
await writeFile(join(WORKSPACE, 'project_brief.json'), JSON.stringify({
  schema: 'su.project-brief.v1',
  project: 'schema-test',
  units: 'mm',
  model: { path: '', expected_size_mm: [1000, 1000, 1000], tolerance_mm: 50 },
  sources: [],
  constraints: [],
  required_names: [],
  forbidden_names: [],
  assets: [],
  non_goals: [],
}), 'utf8')

// ---- validation -------------------------------------------------------------
function validate(tool, value) {
  assert.ok(value !== null && typeof value === 'object' && !Array.isArray(value), `${tool.name}: output must be an object`)
  const schema = tool.output.schema
  assert.equal(schema.additionalProperties, false, `${tool.name}: schema must be closed`)
  const properties = schema.properties ?? {}
  const allowed = new Set(Object.keys(properties))
  for (const key of Object.keys(value)) {
    assert.ok(allowed.has(key), `${tool.name}: returned undeclared key "${key}"`)
  }
  for (const [key, def] of Object.entries(properties)) {
    if (def.required) assert.ok(key in value, `${tool.name}: missing required key "${key}"`)
    if (!(key in value)) continue
    const v = value[key]
    if (v === null) continue
    switch (def.type) {
      case 'string':
        assert.equal(typeof v, 'string', `${tool.name}.${key} must be string`)
        break
      case 'number':
        assert.equal(typeof v, 'number', `${tool.name}.${key} must be number`)
        break
      case 'integer':
        assert.ok(Number.isInteger(v), `${tool.name}.${key} must be integer`)
        break
      case 'boolean':
        assert.equal(typeof v, 'boolean', `${tool.name}.${key} must be boolean`)
        break
      case 'json':
        break
      default:
        break
    }
  }
}

const results = []
async function check(name, args) {
  const tool = tools.get(name)
  assert.ok(tool, `missing tool ${name}`)
  const value = await tool.execute(args, exec)
  validate(tool, value)
  results.push(name)
  return value
}

const status = await check('su_status', {})
assert.equal(status.available, true)
await check('su_install_extension', { force: true })
const ensured = await check('su_ensure', { launch: false })
assert.equal(ensured.install, null, 'autoInstallExtension:false must skip automatic install')
await check('su_run', { script: 'task.rb', preview: true, backup: false })
await check('su_eval', { code: '$dsh_result = 1' })
await check('su_save', { output_path: 'out.skp' })
await check('su_capture', { output_path: 'shot.png' })
await check('su_history', { action: 'list' })
await check('su_history', { action: 'undo', count: 1 })
await check('su_history', { action: 'redo', count: 1 })
await check('su_measure', { from: [0, 0, 0], to: [1, 0, 0] })
await check('su_focus', { ids: [1] })
await check('su_entities', { action: 'list' })
await check('su_entities', { action: 'select', ids: [1] })
await check('su_entities', { action: 'erase', ids: [1] })
await check('su_import', { path: 'input.skp' })
await check('su_export', { path: 'export.dae' })
await check('su_preflight', { brief: 'project_brief.json', no_live: true })
await check('su_pipeline', { action: 'list' })
await check('su_camera', {})
await check('su_camera', { action: 'set', eye: [0, 0, 1000], target: [0, 0, 0], fov: 40 })
await check('su_camera', { action: 'save', name: 'front' })
await check('su_texture', { action: 'list', group: 'screen', max: 10 })
await check('su_texture', { action: 'apply', ids: [1], rotation_deg: 15, flip_u: true })
await check('su_views', { output_dir: 'views', views: ['front', 'top'], width: 320, height: 240 })
await check('su_undo', { count: 1 })
await check('su_redo', { count: 1 })
await check('su_stop', { wait_ms: 2000 })

// every tool was exercised
assert.deepEqual([...new Set(results)].sort(), [...tools.keys()].sort(), 'every tool must be schema-checked')
assert.ok(seen.includes('quit'))

await rm(ROOT, { recursive: true, force: true })
console.log(JSON.stringify({ ok: true, checked: [...new Set(results)].sort(), bridgeCommands: [...new Set(seen)].sort() }, null, 2))

