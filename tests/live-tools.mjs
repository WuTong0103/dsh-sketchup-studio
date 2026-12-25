// 真机回归：相机 / 贴图 / 截图 render_mode / su_run preview+audit。
// 需要 SketchUp + 扩展（1.48.0）在跑：先 node --import ./tests/stubs/register.mjs tests/live-tools.mjs
import assert from 'node:assert/strict';
import { mkdir, rm, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const PKG = dirname(HERE);
const WORK = join(PKG, '.live-tools-work');
const PORT = Number(process.env.DSH_STUDIO_PORT || 47321);

await rm(WORK, { recursive: true, force: true });
await mkdir(WORK, { recursive: true });
const taskPath = join(WORK, 'noop.rb');
await writeFile(taskPath, "$dsh_result = { ok: true, from: 'live-tools' }\n", 'utf8');

const plugin = await import(`../index.js?live=${Date.now()}`);
const CONFIG = {
  sketchupExecutable: '',
  templatePath: '',
  pluginsDirectory: '',
  host: '127.0.0.1',
  port: PORT,
  timeoutMs: 60000,
  launchTimeoutMs: 60000,
  maxOutputChars: 20000,
  restrictToWorkspace: true,
  autoInstallExtension: false,
  registerSkill: false,
  pythonExecutable: '',
  pipelineTimeoutMs: 300000,
  displayUnit: 2,
  backupKeep: 40,
};
const tools = new Map();
plugin.apply({ tools: { register: (tool) => tools.set(tool.name, tool) }, skills: { register() {} } }, CONFIG);
const exec = { agent: { session: { header: { cwd: WORK } } } };
const call = (name, args) => tools.get(name).execute(args, exec);

// 0. 桥在线
const status = await call('su_status', {});
assert.equal(status.available, true, 'bridge must be reachable (run su_ensure first)');
assert.equal(status.extension.installedVersion, status.extension.bundledVersion, 'installed extension must match the bundle');

// 1. 相机：get → set → front → restore
const before = await call('su_camera', { action: 'get' });
assert.ok(before.camera.eye_mm.length === 3, 'camera get returns eye_mm');
const set = await call('su_camera', {
  action: 'set',
  eye: [6000, -8000, 4000],
  target: [0, 0, 800],
  fov: 45,
});
assert.equal(set.action, 'set');
assert.ok(Math.abs(set.camera.eye_mm[0] - 6000) < 1, 'camera set moved the eye');
const front = await call('su_camera', { action: 'front' });
assert.equal(front.action, 'front');
const restored = await call('su_camera', {
  action: 'set',
  eye: before.camera.eye_mm,
  target: before.camera.target_mm,
  up: before.camera.up,
  fov: before.camera.fov ?? 35,
});
assert.ok(Math.abs(restored.camera.eye_mm[0] - before.camera.eye_mm[0]) < 1, 'camera restored');

// 2. 贴图：list 必须是合法结构（没有贴图的模型返回空数组）
const texture = await call('su_texture', { action: 'list', max: 10 });
assert.equal(texture.action, 'list');
assert.ok(Array.isArray(texture.result.faces), 'texture list returns faces[]');
assert.ok('total' in texture.result, 'texture list returns total');

// 3. 截图 + render_mode
const shot = await call('su_capture', {
  output_path: 'shot-render2.png',
  width: 480,
  height: 320,
  render_mode: 2,
});
assert.ok(shot.bytes > 1000, 'capture wrote a PNG');
assert.equal(shot.width, 480);

// 4. su_run：preview 干跑 + backup 关闭 + audit
const run = await call('su_run', { script: taskPath, preview: true, backup: false });
assert.equal(run.preview, true, 'preview flag echoed');
assert.equal(run.result.ok, true);
assert.equal(run.backup, null, 'backup:false keeps no backup');

const audited = await call('su_run', { script: taskPath, backup: false, audit: true });
assert.ok(audited.audit, 'audit returned');
if (!audited.audit.ok) throw new Error(`audit failed: ${audited.audit.error}`);
assert.ok(Number.isInteger(audited.audit.triangles), 'audit reports triangles');

console.log(JSON.stringify({
  ok: true,
  camera: { restored: true },
  textureFaces: texture.result.total,
  captureBytes: shot.bytes,
  audit: { triangles: audited.audit.triangles, collisions: audited.audit.collision_count },
}, null, 2));

