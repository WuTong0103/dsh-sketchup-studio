// Live test through the *tools* (the path a DSH agent actually uses):
// su_ensure installs/launches, then eval/history/measure/capture/save/entities/stop.
//
//   node --import ./tests/stubs/register.mjs tests/ensure-live.mjs
//
// Needs a real SketchUp install (auto-detected, or SU_EXE / SU_TEMPLATE / SU_PLUGINS).
import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { mkdir, rm } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const PKG = dirname(HERE)
const WORKSPACE = join(PKG, '.ensure-workspace')

await mkdir(WORKSPACE, { recursive: true })
const CONFIG = {
  sketchupExecutable: process.env.SU_EXE || '',
  templatePath: process.env.SU_TEMPLATE || '',
  pluginsDirectory: process.env.SU_PLUGINS || '',
  host: '127.0.0.1',
  port: Number(process.env.SU_PORT || 47321),
  timeoutMs: 120000,
  launchTimeoutMs: 240000,
  maxOutputChars: 20000,
  restrictToWorkspace: true,
  autoInstallExtension: true,
  registerSkill: true,
  pythonExecutable: '',
  pipelineTimeoutMs: 600000,
  displayUnit: 2,
}

try {
  const plugin = await import(`../index.js?ensure=${Date.now()}`)
  const tools = new Map()
  plugin.apply({ tools: { register(tool) { tools.set(tool.name, tool) } }, skills: { register() {} } }, CONFIG)
  const exec = { agent: { session: { header: { cwd: WORKSPACE } } } }

  const ensured = await tools.get('su_ensure').execute({}, exec)
  console.log('su_ensure:', JSON.stringify({
    endpoint: ensured.endpoint,
    reused: ensured.reused,
    launched: ensured.launched,
    extension: ensured.extension.installedVersion,
    model: ensured.info?.model?.title,
    workspace: ensured.workspace,
    displayUnit: ensured.setup?.length_unit,
  }, null, 2))
  assert.equal(ensured.ping.pong, true)
  assert.equal(ensured.info.has_model, true)
  assert.equal(ensured.workspace, WORKSPACE)
  assert.ok(ensured.extension.upToDate)
  assert.equal(ensured.setup?.length_unit, 2, 'document display unit must be millimetres')

  const status = await tools.get('su_status').execute({}, exec)
  assert.equal(status.available, true)
  assert.equal(status.model !== null, true)
  assert.ok(status.pipeline.python, 'python must be resolvable')
  assert.equal(status.pipeline.dependencies?.ok, true, `python deps: ${JSON.stringify(status.pipeline.dependencies)}`)

  const evaluated = await tools.get('su_eval').execute({ code: '$dsh_result = { "answer" => 40 + 2 }' }, exec)
  assert.equal(evaluated.result.answer, 42)
  assert.equal(evaluated.changed, false)

  const built = await tools.get('su_eval').execute({
    code: [
      'ents = Sketchup.active_model.entities',
      'f = ents.add_face([0,0,0].map { |v| v.mm }, [1000.mm,0,0], [1000.mm,1000.mm,0], [0,1000.mm,0])',
      'f.pushpull(1000.mm) if f',
      '$dsh_result = { "built" => true }',
    ].join("\n"),
  }, exec)
  assert.equal(built.changed, true)
  assert.ok(built.countsAfter.entities >= 6)

  const measured = await tools.get('su_measure').execute({ from: [0, 0, 0], to: [0, 1000, 0] }, exec)
  assert.equal(measured.distanceMm, 1000)

  const history = await tools.get('su_history').execute({ action: 'list' }, exec)
  assert.equal(history.action, 'list')
  assert.ok(history.result.available_methods)

  // preview: build a second box, roll it back, prove counts are unchanged
  const beforePreview = await tools.get('su_entities').execute({ action: 'list', limit: 50 }, exec)
  const previewed = await tools.get('su_eval').execute({
    code: 'Sketchup.active_model.entities.add_face([0,0,0].map { |v| v.mm }, [2000.mm,0,0], [2000.mm,2000.mm,0], [0,2000.mm,0])',
    preview: true,
  }, exec)
  assert.equal(previewed.preview, true)
  assert.equal(previewed.changed, true)
  assert.ok(previewed.previewNote, 'preview must report the rollback')
  const afterPreview = await tools.get('su_entities').execute({ action: 'list', limit: 50 }, exec)
  assert.equal(afterPreview.result.counts.top_level, beforePreview.result.counts.top_level)

  const captured = await tools.get('su_capture').execute({ output_path: 'qa/ensure.png', width: 900, height: 600 }, exec)
  assert.ok(existsSync(captured.imagePath))
  assert.ok(captured.bytes > 1000)

  const saved = await tools.get('su_save').execute({ output_path: 'qa/ensure.skp' }, exec)
  assert.equal(saved.saved, true)
  assert.ok(saved.bytes > 1000)

  // export must refuse to clobber an existing file unless explicitly allowed
  await assert.rejects(
    () => tools.get('su_export').execute({ path: 'qa/ensure.skp' }, exec),
    /already exists|allow_overwrite/u,
  )

  const entities = await tools.get('su_entities').execute({ action: 'list', limit: 5 }, exec)
  assert.ok(Array.isArray(entities.result.entities))

  // select + erase by entityID, then erase all (needs confirm)
  const firstId = entities.result.entities.find((row) => typeof row.id === 'number')?.id
  if (typeof firstId === 'number') {
    const selected = await tools.get('su_entities').execute({ action: 'select', ids: [firstId] }, exec)
    assert.ok(selected.result.selected.includes(firstId))
    const erased = await tools.get('su_entities').execute({ action: 'erase', ids: [firstId] }, exec)
    assert.ok(erased.result.erased >= 1)
  }
  await assert.rejects(
    () => tools.get('su_entities').execute({ action: 'erase', all: true }, exec),
    /confirm/u,
  )
  const wiped = await tools.get('su_entities').execute({ action: 'erase', all: true, confirm: true }, exec)
  assert.ok(wiped.result.erased >= 0)

  const stopped = await tools.get('su_stop').execute({ wait_ms: 30000 }, exec)
  assert.equal(stopped.closed, true)

  console.log('\nENSURE LIVE TEST PASSED')
} catch (error) {
  console.error('\nENSURE LIVE TEST FAILED:', error)
  process.exitCode = 1
} finally {
  await rm(WORKSPACE, { recursive: true, force: true })
}

