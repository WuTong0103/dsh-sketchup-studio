// DAE-import + undo/preview regression (SketchUp 2026.2.243, Ruby 3.2.2).
//
// Background: preview on a no-op used to call Sketchup.undo unconditionally.
// After a DAE import that undo removed the *previous* operation (the import),
// leaving SketchUp in a state where the next undoable eval/audit crashed with a
// native BUG SPLAT. `ops.rb` now rolls preview back with abort_operation,
// without touching the undo stack. This test locks that behaviour down.
//
// Run on a freshly opened SketchUp (template model, bridge reachable):
//   node --import ./tests/stubs/register.mjs tests/live-dae-regression.mjs
// Optional real-model copy:
//   SU_DAE_TEST_REAL_SKP=<path-to-copy.skp> node --import ... tests/live-dae-regression.mjs
//
// The test writes a scratch model inside the package tree (gitignored). It does
// NOT delete the scratch dir while the active document lives in it.
import assert from 'node:assert/strict'
import { access, copyFile, mkdir, readFile, rm, writeFile } from 'node:fs/promises'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { SuBridgeClient } from '../lib/su-bridge.js'

const HERE = dirname(fileURLToPath(import.meta.url))
const PKG = dirname(HERE)
const WORK = join(PKG, `.live-dae-work-${process.pid}-${Date.now()}`)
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
const ping = await client.ping(5000)
assert.ok(ping?.pong === true, 'SketchUp bridge must be reachable (run su_ensure first; use a fresh template model)')

await mkdir(WORK, { recursive: true })
await rm(join(WORK, 'template-export.dae'), { force: true })

// Self-authored minimal COLLADA (one triangle) — no third-party content.
const MINI_DAE = [
  '<?xml version="1.0" encoding="utf-8"?>',
  '<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">',
  '  <asset><contributor><authoring_tool>dsh-sketchup-studio synthetic fixture</authoring_tool></contributor>',
  '    <created>2026-12-25T00:00:00Z</created><modified>2026-12-25T00:00:00Z</modified>',
  '    <unit name="meter" meter="1"/><up_axis>Z_UP</up_axis></asset>',
  '  <library_geometries><geometry id="tri-mesh" name="tri"><mesh>',
  '    <source id="tri-positions"><float_array id="tri-positions-array" count="9">0 0 0 0.1 0 0 0 0.1 0</float_array>',
  '      <technique_common><accessor source="#tri-positions-array" count="3" stride="3"><param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/></accessor></technique_common></source>',
  '    <vertices id="tri-vertices"><input semantic="POSITION" source="#tri-positions"/></vertices>',
  '    <triangles count="1"><input semantic="VERTEX" source="#tri-vertices" offset="0"/><p>0 1 2</p></triangles>',
  '  </mesh></geometry></library_geometries>',
  '  <library_visual_scenes><visual_scene id="Scene" name="Scene"><node id="tri-node" name="tri-node"><instance_geometry url="#tri-mesh"/></node></visual_scene></library_visual_scenes>',
  '  <scene><instance_visual_scene url="#Scene"/></scene>',
  '</COLLADA>',
  '',
].join('\n')
await writeFile(join(WORK, 'mini.dae'), MINI_DAE, 'utf8')
const ADD_TRIANGLE = [
  'pts = [[0,0,0],[100,0,0],[0,100,0]].map { |a| Geom::Point3d.new(a[0].mm, a[1].mm, a[2].mm) }',
  'Sketchup.active_model.entities.add_face(pts)',
  '$dsh_result = { added: true }',
].join('\n')
const taskPath = join(WORK, 'noop.rb')
await writeFile(taskPath, "$dsh_result = { ok: true, from: 'dae-regression' }\n", 'utf8')

const plugin = await import(`../index.js?daeRegression=${Date.now()}`)
const CONFIG = {
  sketchupExecutable: '', templatePath: '', pluginsDirectory: '',
  host: '127.0.0.1', port: PORT, timeoutMs: 180000, launchTimeoutMs: 60000,
  maxOutputChars: 20000, restrictToWorkspace: true, autoInstallExtension: false,
  registerSkill: false, pythonExecutable: '', pipelineTimeoutMs: 300000,
  displayUnit: 2, backupKeep: 40, backupMaxMb: 1024,
}
const tools = new Map()
plugin.apply({ tools: { register: (tool) => tools.set(tool.name, tool) }, skills: { register() {} } }, CONFIG)
const exec = { agent: { session: { header: { cwd: WORK } } } }
const call = (name, args) => tools.get(name).execute(args, exec)
const info = async () => client.info(60000)
const definitions = async () => (await info()).counts.definitions
const pingOk = async (where) => {
  const p = await client.ping(5000)
  assert.ok(p?.pong === true, `bridge must stay alive after ${where}`)
  return p
}
const results = {}

// ---- fresh template baseline -------------------------------------------------
const initial = await info()
assert.ok(Number.isInteger(initial.counts.definitions), 'initial definitions count')
const d0 = initial.counts.definitions
const t0 = initial.counts.top_level
assert.ok(t0 >= 1, 'expected the template model to be open (top-level entities >= 1)')
const exported = await call('su_export', { path: 'template-export.dae' })
assert.equal(exported.exported, true)
await access(join(WORK, 'template-export.dae'))

// ---- 1) import synthetic minimal DAE ----------------------------------------
const imp1 = await call('su_import', { path: 'mini.dae' })
assert.equal(imp1.imported, true)
const d1 = await definitions()
assert.ok(d1 > d0, `import must add a definition (before ${d0}, after ${d1})`)
await pingOk('import mini.dae')
results.importMinimal = { definitionsBefore: d0, after: d1 }

// ---- 2) su_run preview on a no-op must not touch the previous op (import) ----
const pv = await call('su_run', { script: taskPath, preview: true, backup: false })
assert.equal(pv.preview, true)
assert.equal(pv.result.ok, true)
assert.equal(await definitions(), d1, 'no-op preview must NOT undo the preceding DAE import')
assert.match(String(pv.previewNote), /未产生可撤销|未改变/u)
await pingOk('su_run preview')
results.noopPreviewPreservesImport = true

// ---- 3) ordinary su_run (undoable) after import -----------------------------
const r1 = await call('su_run', { script: taskPath, backup: false })
assert.equal(r1.result.ok, true)
assert.equal(await definitions(), d1)
await pingOk('su_run normal')
results.runAfterImport = true

// ---- 4) su_eval after import -------------------------------------------------
const e1 = await call('su_eval', { code: '$dsh_result = { ok: true }' })
assert.equal(e1.result.ok, true)
assert.equal(await definitions(), d1)
await pingOk('su_eval')
results.evalAfterImport = true

// ---- 5) preview with a real change rolls back via abort (does not undo import)
const beforeChange = await info()
const pvc = await call('su_eval', { code: ADD_TRIANGLE, preview: true })
assert.equal(pvc.preview, true)
assert.equal(pvc.changed, true, 'preview of a real change must report it')
assert.match(String(pvc.previewNote), /回滚/u)
const afterPvc = await info()
assert.equal(afterPvc.counts.top_level, beforeChange.counts.top_level, 'preview change must be rolled back')
assert.equal(afterPvc.counts.definitions, d1, 'preview change must not undo the import either')
await pingOk('su_eval preview change')
const e2 = await call('su_eval', { code: '$dsh_result = { ok: true }' })
assert.equal(e2.result.ok, true)
await pingOk('eval after preview change')
results.previewRealChangeRolledBack = true

// ---- 6) audit after import ----------------------------------------------------
const audited = await call('su_run', { script: taskPath, backup: false, audit: true })
assert.equal(audited.result.ok, true)
assert.ok(audited.audit?.ok, `audit failed: ${audited.audit?.error || 'unknown'}`)
assert.ok(Number.isInteger(audited.audit.triangles), 'audit returns triangle count')
assert.equal(await definitions(), d1)
await pingOk('su_run audit')
results.auditAfterImport = { triangles: audited.audit.triangles, collisions: audited.audit.collision_count }

// ---- 7) undo / redo after import: must act on our new op, not the import -----
const beforeOp = await info()
const grow = await call('su_eval', { code: ADD_TRIANGLE })
assert.equal(grow.changed, true)
const afterGrow = await info()
assert.ok(afterGrow.counts.top_level > beforeOp.counts.top_level, 'committed face must persist')
const undone = await call('su_undo', { count: 1 })
assert.ok((undone.undone ?? undone.result?.undone ?? 0) >= 1, `undo failed: ${JSON.stringify(undone).slice(0, 200)}`)
const afterUndo = await info()
assert.equal(afterUndo.counts.top_level, beforeOp.counts.top_level, 'undo must remove the face just added')
assert.equal(afterUndo.counts.definitions, d1, 'undo must not remove the imported DAE definition')
const redone = await call('su_redo', { count: 1 })
assert.ok((redone.redone ?? redone.result?.redone ?? 0) >= 1, `redo failed: ${JSON.stringify(redone).slice(0, 200)}`)
assert.equal((await info()).counts.top_level, afterGrow.counts.top_level, 'redo must restore the added face')
assert.equal(await definitions(), d1)
await call('su_undo', { count: 1 })
assert.equal((await info()).counts.top_level, beforeOp.counts.top_level)
await pingOk('undo/redo')
results.undoRedo = true

// ---- 8) save, reopen, then preview / eval / audit again ----------------------
const saved = await call('su_save', { output_path: 'dae-saved.skp' })
assert.equal(saved.saved, true)
await client.call('open', { path: join(WORK, 'dae-saved.skp') }, { timeoutMs: 120000 })
await new Promise((r) => setTimeout(r, 1500))
await pingOk('reopen')
assert.equal(await definitions(), d1, 'reopened model keeps the imported definition')
const pv2 = await call('su_run', { script: taskPath, preview: true, backup: false })
assert.equal(pv2.preview, true)
assert.equal(await definitions(), d1)
const e3 = await call('su_eval', { code: '$dsh_result = { ok: true }' })
assert.equal(e3.result.ok, true)
const audited2 = await call('su_run', { script: taskPath, backup: false, audit: true })
assert.ok(audited2.audit?.ok, `audit after reopen failed: ${audited2.audit?.error || 'unknown'}`)
await pingOk('post-reopen preview/eval/audit')
results.saveReopenPreviewEvalAudit = true

// ---- 9) consecutive imports (same + different source) ------------------------
const dBeforeMore = await definitions()
for (let i = 0; i < 2; i += 1) {
  const imp = await call('su_import', { path: 'mini.dae' })
  assert.equal(imp.imported, true)
}
const dAfterMini = await definitions()
assert.ok(dAfterMini >= dBeforeMore, 'repeated imports should not lose previous definitions')
const impTemplate = await call('su_import', { path: 'template-export.dae' })
assert.equal(impTemplate.imported, true)
const dAfterTemplate = await definitions()
assert.ok(dAfterTemplate >= dAfterMini, 'importing the template-exported DAE should work')
await pingOk('consecutive imports')
const pv3 = await call('su_eval', { code: '$dsh_result = { ok: true }', preview: true })
assert.equal(pv3.preview, true)
assert.equal(await definitions(), dAfterTemplate, 'preview after consecutive imports must keep all definitions')
const audited3 = await call('su_run', { script: taskPath, backup: false, audit: true })
assert.ok(audited3.audit?.ok, `audit after consecutive imports failed: ${audited3.audit?.error || 'unknown'}`)
await pingOk('audit after consecutive imports')
results.consecutiveImports = { before: dBeforeMore, afterMini2: dAfterMini, afterTemplateExport: dAfterTemplate }

// ---- 10) optional real project-model copy ------------------------------------
const realSource = process.env.SU_DAE_TEST_REAL_SKP
if (realSource) {
  const realCopy = join(WORK, 'real-model-copy.skp')
  await copyFile(resolve(realSource), realCopy)
  // Save first: Sketchup.open_file blocks on an unsaved-changes prompt and the
  // bridge request then times out (observed). Opening only saved models avoids it.
  const savedBeforeOpen = await call('su_save', { output_path: 'before-real-open.skp' })
  assert.equal(savedBeforeOpen.saved, true)
  await client.call('open', { path: realCopy }, { timeoutMs: 120000 })
  await new Promise((r) => setTimeout(r, 1500))
  await pingOk('open real-model copy')
  const real0 = await info()
  const bi0 = await definitions()
  assert.equal(real0.counts.definitions, bi0)
  const realImport = await call('su_import', { path: 'mini.dae' })
  assert.equal(realImport.imported, true)
  const bi1 = await definitions()
  assert.ok(bi1 > bi0, 'import into real-model copy should add a definition')
  const realPv = await call('su_run', { script: taskPath, preview: true, backup: false })
  assert.equal(realPv.preview, true)
  assert.equal(await definitions(), bi1, 'no-op preview on real model must keep imported definition')
  const realEval = await call('su_eval', { code: '$dsh_result = { ok: true }' })
  assert.equal(realEval.result.ok, true)
  const realAudit = await call('su_run', { script: taskPath, backup: false, audit: true })
  assert.ok(realAudit.audit?.ok, `audit on real-model copy failed: ${realAudit.audit?.error || 'unknown'}`)
  // undo/redo of a real new operation on the real-model copy
  const rb = await info()
  const rg = await call('su_eval', { code: ADD_TRIANGLE })
  assert.equal(rg.changed, true)
  const rgAfter = await info()
  assert.ok(rgAfter.counts.top_level > rb.counts.top_level, 'face must persist on the real-model copy')
  const ru = await call('su_undo', { count: 1 })
  assert.ok((ru.undone ?? ru.result?.undone ?? 0) >= 1)
  assert.equal((await info()).counts.top_level, rb.counts.top_level)
  const rr = await call('su_redo', { count: 1 })
  assert.ok((rr.redone ?? rr.result?.redone ?? 0) >= 1)
  assert.equal((await info()).counts.top_level, rgAfter.counts.top_level)
  await pingOk('real-model undo/redo')
  const rs = await call('su_save', { output_path: 'real-model-after-import.skp' })
  assert.equal(rs.saved, true)
  await client.call('open', { path: join(WORK, 'real-model-after-import.skp') }, { timeoutMs: 120000 })
  await new Promise((r) => setTimeout(r, 1500))
  await pingOk('reopen real-model copy')
  assert.ok((await call('su_run', { script: taskPath, preview: true, backup: false })).preview)
  assert.ok((await call('su_run', { script: taskPath, backup: false, audit: true })).audit?.ok)
  await pingOk('real-model post-reopen preview/audit')
  results.realModel = { definitionsBefore: bi0, afterImport: bi1, auditTriangles: realAudit.audit.triangles, redo: true }
} else {
  results.realModel = 'SKIP (SU_DAE_TEST_REAL_SKP not set)'
}

// The active document lives in WORK; leave the scratch dir (gitignored) and report it.
console.log(JSON.stringify({ ok: true, workDir: WORK, results }, null, 2))
