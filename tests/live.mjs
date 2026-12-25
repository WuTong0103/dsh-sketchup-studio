// Live end-to-end test against a real SketchUp install.
//
//   node tests/live.mjs            # install/update extension, launch, exercise, quit
//   SU_KEEP=1 node tests/live.mjs  # leave SketchUp running afterwards
//
// It never touches a document you already have open: it refuses to run while a
// bridge answers, and it launches its own SketchUp instance with the template.
import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { copyFile, mkdir, writeFile } from 'node:fs/promises'
import { spawn } from 'node:child_process'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import { SuBridgeClient } from '../lib/su-bridge.js'
import {
  ensureExtension,
  writeBridgeConfig,
  readBridgeConfig,
  launchSketchUp,
  waitForBridge,
  waitForBridgeClosed,
  defaultPluginsDirectory,
  detectSketchUpExecutable,
  detectTemplatePath,
  bridgeDataDirectory,
  EXTENSION_DIR_NAME,
} from '../lib/sketchup-extension.js'

const HERE = dirname(fileURLToPath(import.meta.url))
const PKG = dirname(HERE)
const PORT = Number(process.env.SU_PORT || 47321)
const WORKSPACE = resolve(process.env.DSH_TEST_WORKSPACE || join(PKG, '.live-workspace'))
const PYTHON = process.env.DSH_PYTHON || process.env.PYTHON || 'python'

const existingBridge = readBridgeConfig()
const client = new SuBridgeClient({
  port: PORT,
  timeoutMs: 120000,
  token: existingBridge?.token ?? null,
})

function log(step, value) {
  console.log(`\n== ${step}`)
  if (value !== undefined) console.log(JSON.stringify(value, null, 2))
}

const already = await client.ping(1500)
if (already) {
  console.error(`A bridge is already answering on ${client.endpoint}; refusing to touch it.`)
  process.exit(2)
}

const pluginsDirectory = process.env.SU_PLUGINS || defaultPluginsDirectory()
const executable = process.env.SU_EXE || detectSketchUpExecutable()
const templatePath = process.env.SU_TEMPLATE || detectTemplatePath()
if (!pluginsDirectory) throw new Error('no SketchUp Plugins directory found')
if (!executable) throw new Error('no SketchUp executable found (set SU_EXE)')

await mkdir(WORKSPACE, { recursive: true })
await mkdir(join(WORKSPACE, 'shots'), { recursive: true })
await mkdir(join(WORKSPACE, 'qa'), { recursive: true })

log('extension install', await ensureExtension(PKG, { pluginsDirectory, force: true }))
log('shared config', await writeBridgeConfig({
  port: PORT,
  workspace: WORKSPACE,
  shots: join(WORKSPACE, 'shots'),
}))
// 1.48+ bridge requires the shared token. writeBridgeConfig may have just
// generated one, so refresh the client token before waiting for the bridge.
const freshBridge = readBridgeConfig()
if (typeof freshBridge?.token === 'string' && freshBridge.token.length >= 32) client.token = freshBridge.token

const launched = launchSketchUp({ executable, templatePath })
log('launched SketchUp', launched)
const ping = await waitForBridge(client, { launchTimeoutMs: 240000 })
log('ping', ping)

let exitCode = 0
try {
  assert.equal(ping.pong, true)
  assert.ok(Array.isArray(ping.actions))
  for (const action of ['eval', 'info', 'measure', 'undo', 'redo', 'history', 'shot', 'focus', 'select', 'erase']) {
    assert.ok(ping.actions.includes(action), `action ${action} missing from bridge`)
  }
  assert.equal(ping.units, 'mm')

  const info = await client.info()
  log('info', { hasModel: info.has_model, counts: info.counts, bbox: info.model_bbox, model: info.model && info.model.bounds_m })
  assert.equal(info.has_model, true)
  assert.ok(info.model && 'bounds_m' in info.model, 'DSH-style model summary present')

  // ---- eval: build a 1 m box in mm ---------------------------------------
  const built = await client.eval([
    'ents = Sketchup.active_model.entities',
    "pts = [[0,0,0],[1000,0,0],[1000,1000,0],[0,1000,0]].map { |a| Geom::Point3d.new(a[0].mm, a[1].mm, a[2].mm) }",
    'face = ents.add_face(pts)',
    "face.pushpull(1000.mm) if face",
    '{ ok: true, entities: ents.size }',
  ], { print: true, opName: 'live box' })
  log('eval build', { changed: built.changed, delta: built.delta, counts: built.counts_after, values: built.values })
  assert.equal(built.changed, true)
  assert.ok(built.counts_after.entities >= 1)

  const measured = await client.measure([0, 0, 0], [1000, 0, 0])
  log('measure', measured)
  assert.equal(measured.distance_mm, 1000)

  const shot = await client.call('capture', {
    path: join(WORKSPACE, 'shots', 'live-box.png'),
    width: 1200,
    height: 800,
    zoom: true,
  })
  const shotData = shot.result
  log('capture', shotData)
  assert.ok(existsSync(shotData.path), `screenshot missing: ${shotData.path}`)

  const history = await client.history()
  log('history', { counts: history.counts, sketchupUndo: history.available_methods['Sketchup.undo'] })

  const undone = await client.undo(1)
  log('undo', undone)
  assert.ok(undone.undone >= 1)

  const redone = await client.redo(1)
  log('redo', redone)
  assert.ok(redone.redone >= 1)

  // ---- preview: dry run must leave the model unchanged --------------------
  const before = await client.info()
  const preview = await client.eval([
    'ents = Sketchup.active_model.entities',
    'ents.add_face([0,0,0].map { |v| v.mm }, [2000.mm,0,0], [2000.mm,2000.mm,0], [0,2000.mm,0])',
    '{ previewed: true }',
  ], { preview: true, print: true })
  log('preview', { changed: preview.changed, note: preview.preview_undo, ms: preview.ms })
  assert.equal(preview.changed, true)
  assert.ok(preview.preview_undo)
  const after = await client.info()
  assert.equal(after.counts.top_level, before.counts.top_level, 'preview must roll back')

  // ---- su_run: task script with su_kit + su_parts ------------------------
  const scriptPath = join(WORKSPACE, 'live_task.rb')
  await writeFile(scriptPath, `# live test task script
require 'su_kit'
require 'su_parts'

k = SuKit::Kit.new
k.reset
ents = Sketchup.active_model.entities
made = DSH::SuStudio::Parts.wall(ents, 'WI-内墙', 'v', 0, 120, [0, 3000], 0, 2800, [])
$dsh_result = {
  'tag' => $ARGS['tag'],
  'wall' => made.keys.map(&:to_s).sort,
  'counts' => k.counts,
  'bbox_mm' => k.bbox_mm
}
`, 'utf8')
  const ran = await client.run(scriptPath, { tag: 'live' }, { timeoutMs: 120000 })
  log('run', { changed: ran.changed, result: ran.result, counts: ran.counts_after })
  assert.equal(ran.result.tag, 'live')
  assert.ok(Array.isArray(ran.result.wall))
  assert.ok(ran.counts_after.entities >= 1)

  // ---- undo everything the run created, then erase ----------------------
  const cleared = await client.erase({ all: true, confirm: true })
  log('erase all', cleared)
  assert.ok(cleared.erased >= 1)

  const empty = await client.info()
  assert.equal(empty.counts.top_level, 0)

  // ---- optional: drive the real drawing pipeline (plan JSON -> geometry) --
  if (process.env.SU_PIPELINE_PLAN) {
    const planSource = resolve(process.env.SU_PIPELINE_PLAN)
    assert.ok(existsSync(planSource), `plan JSON not found: ${planSource}`)
    const planTarget = join(WORKSPACE, 'plans', 'live-plan.json')
    await mkdir(dirname(planTarget), { recursive: true })
    await copyFile(planSource, planTarget)
    const build = spawn(PYTHON, [join(PKG, 'pipeline', 'tools', 'build', 'build_from_json.py'), planTarget, '--confirm', '--shot', 'pipeline-build'], {
      env: { ...process.env, DSH_STUDIO_PORT: String(PORT), PYTHONIOENCODING: 'utf-8' },
      windowsHide: true,
    })
    let buildOut = ''
    let buildErr = ''
    build.stdout.setEncoding('utf8')
    build.stderr.setEncoding('utf8')
    build.stdout.on('data', (chunk) => { buildOut += chunk })
    build.stderr.on('data', (chunk) => { buildErr += chunk })
    const buildCode = await new Promise((resolvePromise) => build.on('close', resolvePromise))
    log('pipeline build_from_json', {
      code: buildCode,
      stdout: buildOut.trim().slice(-2500),
      stderr: buildErr.trim().slice(-1200),
    })
    assert.equal(buildCode, 0, `pipeline build failed: ${buildErr || buildOut}`)
    assert.match(buildOut, /k=stair[^\n]*ok=True/u, "stair warnings must not mark the part as failed")
    const built_info = await client.info()
    log('pipeline model', { counts: built_info.counts, bbox: built_info.model_bbox })
    assert.ok(built_info.counts.top_level >= 3, 'pipeline should create several top-level groups')
    const pipelineShot = join(WORKSPACE, 'qa', 'pipeline.png')
    await client.capture(pipelineShot, { width: 1400, height: 950, zoom: true })
    assert.ok(existsSync(pipelineShot))
  }

  // ---- the Python client must reach the same bridge ---------------------
  const py = spawn(PYTHON, [join(PKG, 'pipeline', 'sk_client.py'), 'ping'], {
    env: { ...process.env, DSH_STUDIO_PORT: String(PORT), PYTHONIOENCODING: 'utf-8' },
    windowsHide: true,
  })
  let pyOut = ''
  let pyErr = ''
  py.stdout.setEncoding('utf8')
  py.stderr.setEncoding('utf8')
  py.stdout.on('data', (chunk) => { pyOut += chunk })
  py.stderr.on('data', (chunk) => { pyErr += chunk })
  const pyCode = await new Promise((resolvePromise) => py.on('close', resolvePromise))
  log('python sk_client ping', { code: pyCode, stdout: pyOut.trim().slice(0, 400), stderr: pyErr.trim().slice(0, 400) })
  assert.equal(pyCode, 0)
  assert.match(pyOut, /pong/)

  // ---- bridge-envelope shot through the Python client -------------------
  const pyShot = spawn(PYTHON, [join(PKG, 'pipeline', 'sk_client.py'), 'shot', '--name', 'py-look', '--width', '900', '--height', '600'], {
    env: { ...process.env, DSH_STUDIO_PORT: String(PORT), PYTHONIOENCODING: 'utf-8' },
    windowsHide: true,
  })
  let pyShotOut = ''
  let pyShotErr = ''
  pyShot.stdout.setEncoding('utf8')
  pyShot.stderr.setEncoding('utf8')
  pyShot.stdout.on('data', (chunk) => { pyShotOut += chunk })
  pyShot.stderr.on('data', (chunk) => { pyShotErr += chunk })
  const pyShotCode = await new Promise((resolvePromise) => pyShot.on('close', resolvePromise))
  log('python sk_client shot', { code: pyShotCode, stdout: pyShotOut.trim().slice(0, 400), stderr: pyShotErr.trim().slice(0, 400) })
  assert.equal(pyShotCode, 0, `python shot failed: ${pyShotErr}`)
  const pyShotPath = /"path":\s*"([^"]+)"/u.exec(pyShotOut)?.[1]
  assert.ok(pyShotPath && existsSync(pyShotPath), `python shot missing: ${pyShotPath}`)

  // ---- screenshot written through su_capture-style path -----------------
  const capturePath = join(WORKSPACE, 'qa', 'live.png')
  await client.capture(capturePath, { width: 1200, height: 800, zoom: true })
  assert.ok(existsSync(capturePath))
  log('capture (cmd protocol)', { path: capturePath })

  console.log('\nLIVE TEST PASSED')
} catch (error) {
  exitCode = 1
  console.error('\nLIVE TEST FAILED:', error)
} finally {
  if (process.env.SU_KEEP !== '1') {
    log('quit', await client.quit())
    log('bridge closed', await waitForBridgeClosed(client, { waitMs: 30000 }))
  }
  log('bridge data dir', bridgeDataDirectory())
  log('extension dir', join(pluginsDirectory, EXTENSION_DIR_NAME))
  process.exit(exitCode)
}





