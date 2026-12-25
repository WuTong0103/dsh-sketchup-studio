// ============================================================================
// dsh-sketchup-studio — DeepSeek Harness ↔ SketchUp 统一插件
// ----------------------------------------------------------------------------
// 合并两套东西：
//   · dsh-su             —— DSH 原生工具层（18 个 su_* 工具 + 自动装扩展 + 启动
//                           SketchUp + 工作区路径围栏）
//   · dsh-sketchup-bridge —— SketchUp 侧命令面（undo/redo/history/measure/
//                           focus/select/erase/import/export、预览干跑）与
//                           图纸→模型工具链（DXF/图片 → plan JSON → 几何）
//
// 一个插件、一个 SketchUp 扩展、一个端口（默认 47321），两种协议信封。
// Tools: su_status su_install_extension su_ensure su_run su_eval su_save
//        su_capture su_stop su_history su_measure su_focus su_entities
//        su_import su_export su_preflight su_pipeline su_camera su_texture
// Skills: sketchup-modeling（怎么建模）, sketchup-drawings（从图纸开始）
// ============================================================================
import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { mkdir, lstat, readFile, readdir, realpath, stat, unlink } from 'node:fs/promises'
import { spawn, spawnSync } from 'node:child_process'
import net from 'node:net'
import { basename, dirname, extname, isAbsolute, join, relative, resolve, win32 } from 'node:path'
import { fileURLToPath } from 'node:url'

import { defineTool } from '@deepseek-ai/dsh-tools'
import Schema from '@deepseek-ai/schemastery'

import { SuBridgeClient } from './lib/su-bridge.js'
import {
  ensureExtension,
  writeBridgeConfig,
  readBridgeConfig,
  sketchupProcesses,
  launchSketchUp,
  waitForBridge,
  waitForBridgeClosed,
  defaultPluginsDirectory,
  bridgeDataDirectory,
  candidateSketchUpExecutables,
  candidateTemplatePaths,
  detectSketchUpExecutable,
  detectTemplatePath,
  EXTENSION_DIR_NAME,
  LOADER_NAME,
} from './lib/sketchup-extension.js'

export const name = 'su-studio'
export const inject = ['tools', 'skills']

export const Config = Schema.object({
  sketchupExecutable: Schema.string().default(''),
  templatePath: Schema.string().default(''),
  pluginsDirectory: Schema.string().default(''),
  host: Schema.string().default('127.0.0.1'),
  port: Schema.number().default(47321),
  timeoutMs: Schema.number().default(180000),
  launchTimeoutMs: Schema.number().default(240000),
  maxOutputChars: Schema.number().default(20000),
  restrictToWorkspace: Schema.boolean().default(true),
  autoInstallExtension: Schema.boolean().default(true),
  registerSkill: Schema.boolean().default(true),
  pythonExecutable: Schema.string().default(''),
  pipelineTimeoutMs: Schema.number().default(600000),
  // 文档显示单位：2 = 毫米（默认，和脚本/工具一致）；4 = 米。
  displayUnit: Schema.number().default(2),
  // su_run 的模型备份保留份数（0 = 不保留历史，只留最新一份）。1.46 默认每次备份，会无限增长。
  backupKeep: Schema.number().default(40),
  // 备份总容量上限（MB）；超大模型只留份数仍可能占很多空间。
  backupMaxMb: Schema.number().default(1024),
})

const PACKAGE_ROOT = dirname(fileURLToPath(import.meta.url))
const PACKAGE_VERSION = JSON.parse(readFileSync(join(PACKAGE_ROOT, 'package.json'), 'utf8')).version
const PIPELINE_ROOT = join(PACKAGE_ROOT, 'pipeline')
const SKILL_ROOTS = {
  modeling: join(PACKAGE_ROOT, 'skills', 'sketchup-modeling'),
  drawings: join(PACKAGE_ROOT, 'skills', 'sketchup-drawings'),
}

// DSH tool renderers must return content parts, not a bare string.
const renderJson = (value) => [{ type: 'text', text: JSON.stringify(value, null, 2) }]

function clip(text, max) {
  const value = String(text ?? '')
  return value.length <= max ? value : `${value.slice(0, max)}\n… (${value.length - max} chars truncated)`
}

// 把会话里反复出现的 SketchUp/Ruby 错误翻译成下一步动作，避免模型盲目重试。
// 这一段在 1.46.0 里存在（源码在 2026-12-05 的会话快照里恢复出来），1.44.0 没有。
function errorHint(message) {
  const text = String(message ?? '')
  const hints = [
    [/Deleted Entity/i, '旧 Entity 已失效：pushpull/erase 后必须重新取实体，不要复用旧引用。'],
    [/Points are not planar/i, '面不共面：先投影/三角化，或用 su_kit.box / polygon_extrude 生成。'],
    [/undefined method `entities' for.*Entities/i, 'Entities 没有 entities：用 group.entities；只有 Model/Group/Component 才有。'],
    [/undefined method `(perspective|eye=|width=)' for.*Camera/i, '不要手写 Camera API；用 su_camera 设置 eye/target/up/fov。'],
    [/Up vector cannot be parallel/i, 'up 与视线平行：换一个 up（如 +Y）或用 su_camera。'],
    [/zero length vector|Cannot create unit vector/i, '两点重合或法线为零：先检查点距离/面是否退化。'],
    [/Texture#width=|texture.*width=/i, 'Texture 尺寸是只读的；贴图用 su_texture，不要改 Texture#width。'],
    [/dynamic constant assignment/i, '常量不能定义在方法/块内；把 L = ... 移到文件顶层或改成局部变量。'],
    [/INVALID_TOOL_OUTPUT|not lossless JSON/i, '$dsh_result 含非 JSON 对象；用简单 Hash/Array/数字/字符串，或让桥自动 json_safe。'],
    [/cannot reach SketchUp bridge|bridge closed before replying/i, '桥断了：先 su_status 看 SketchUp 是否还在，必要时 su_ensure 重新拉起。'],
    [/reference to deleted Group/i, '组已被 union/erase 消耗：pushpull/union 之后必须重新取组，不要复用旧引用。'],
    [/undefined method `entities' for nil/i, '拿到的是 nil：组可能已被删除或 union 消耗；按名字重新查找后取 .entities。'],
    [/undefined method `position' for.*Face/i, 'Face 没有 position：用 face.vertices.map(&:position) 或 face.bounds.center。'],
    [/get_UVHelper/i, '不要手写 get_UVHelper（需要 TextureWriter）；UV 用 su_texture apply。'],
    [/undefined method `(uw|uv|width=|height=)' for.*Texture/i, 'Texture 的 UV/尺寸是只读的；UV 用 su_texture apply，不要改 Texture 属性。'],
    [/Rendering option could not be set/i, '渲染选项键名无效；渲染模式用 su_capture render_mode（0/1/2），不要直接写 options。'],
    [/bridge timeout after (\d+) ms \(cmd=(\w+)\)/i, '桥超时：脚本可能卡住或 SketchUp 忙。先 su_status 看 requests/served，再用 su_eval preview 分段验证，或给 su_run 加大 timeout_ms。'],
    [/unknown tool "([^"]+)"/i, '工具名不存在：回滚用 su_history（action=undo/redo），打开模型用 su_run/su_eval，截图用 su_capture。'],
  ]
  for (const [pattern, hint] of hints) {
    if (pattern.test(text)) return `\n\n[hint] ${hint}`
  }
  return ''
}

function withHints(error) {
  const message = error instanceof Error ? error.message : String(error)
  return new Error(`${message}${errorHint(message)}`)
}

// ---- output sanitising ---------------------------------------------------------
// DSH requires tool output to be lossless JSON: undefined / NaN / Infinity / BigInt
// all fail the whole call ("value is not lossless JSON"). Sanitise before returning.
function sanitizeJson(value, depth = 0) {
  if (depth > 16) return null
  if (value === null || value === undefined) return null
  const type = typeof value
  if (type === 'string' || type === 'boolean') return value
  if (type === 'number') return Number.isFinite(value) ? value : null
  if (type === 'bigint') return value.toString()
  if (type === 'function' || type === 'symbol') return null
  if (Array.isArray(value)) return value.map((item) => sanitizeJson(item, depth + 1))
  if (type === 'object') {
    if (value instanceof Date) return value.toISOString()
    const result = {}
    for (const [key, item] of Object.entries(value)) {
      if (item === undefined) continue
      result[key] = sanitizeJson(item, depth + 1)
    }
    return result
  }
  return null
}

// ---- diagnostics ---------------------------------------------------------------
function probePort(host, port, timeoutMs = 600) {
  return new Promise((resolvePromise) => {
    const socket = net.createConnection({ host, port })
    let settled = false
    const finish = (value) => {
      if (settled) return
      settled = true
      socket.removeAllListeners()
      socket.destroy()
      resolvePromise(value)
    }
    socket.setTimeout(timeoutMs)
    socket.once('connect', () => finish(true))
    socket.once('timeout', () => finish(false))
    socket.once('error', () => finish(false))
  })
}

async function readReadyFile() {
  const file = join(bridgeDataDirectory(), 'logs', 'ready.json')
  try {
    const [raw, info] = await Promise.all([readFile(file, 'utf8'), stat(file)])
    return { path: file, time: info.mtime.toISOString(), ready: JSON.parse(raw) }
  } catch {
    return { path: file, time: null, ready: null }
  }
}

async function extensionStateSafe(config) {
  try {
    return await extensionState(config)
  } catch (error) {
    return {
      bundledVersion: null,
      installedVersion: null,
      upToDate: false,
      error: error instanceof Error ? error.message : String(error),
      hint: '插件文件不完整（缺 sketchup/dsh_su_studio/VERSION 或 package.json）。重新运行 install_bundle 安装插件，再 su_install_extension。',
    }
  }
}

function assertConfig(config) {
  for (const key of ['port', 'timeoutMs', 'launchTimeoutMs', 'maxOutputChars', 'pipelineTimeoutMs']) {
    if (!Number.isFinite(config[key]) || config[key] <= 0) {
      throw new Error(`su-studio: ${key} must be a positive finite number`)
    }
  }
  if (!Number.isInteger(config.port) || config.port < 1 || config.port > 65535) {
    throw new Error('su-studio: port must be an integer in 1..65535')
  }
  for (const key of ['sketchupExecutable', 'templatePath', 'pluginsDirectory', 'host', 'pythonExecutable']) {
    if (typeof config[key] !== 'string') throw new Error(`su-studio: ${key} must be a string`)
  }
}

/** Resolve SketchUp executable + startup template: explicit config wins,
 *  otherwise common install locations are probed. */
function resolveRuntimePaths(config) {
  const configuredExecutable = config.sketchupExecutable.trim()
  const configuredTemplate = config.templatePath.trim()
  const executable = configuredExecutable || detectSketchUpExecutable() || ''
  const templatePath = configuredTemplate || detectTemplatePath() || ''
  return {
    executable,
    templatePath,
    executableSource: configuredExecutable ? 'config' : executable ? 'auto-detected' : 'missing',
    templateSource: configuredTemplate ? 'config' : templatePath ? 'auto-detected' : 'missing',
    candidates: {
      executables: candidateSketchUpExecutables(),
      templates: candidateTemplatePaths().slice(0, 12),
    },
  }
}

// ---- workspace helpers ------------------------------------------------------
function sessionWorkspace(exec) {
  const cwd = exec?.agent?.session?.header?.cwd
  return resolve(typeof cwd === 'string' && cwd.trim() !== '' ? cwd : process.cwd())
}

function isWithin(root, target) {
  const rel = relative(root, target)
  return rel === '' || (rel !== '..' && !rel.startsWith(`..${process.platform === 'win32' ? '\\' : '/'}`) && !isAbsolute(rel))
}

// Resolve the nearest existing ancestor so a not-yet-created output path is
// still checked against symlink/junction escapes (e.g. workspace/link -> outside).
// Any resolution error is fatal for the guard: we never fall back to a lexical
// path, because that would turn an unverifiable target into an allowed one.
async function canonicalizeForGuard(target) {
  let cursor = target
  const suffix = []
  while (true) {
    try {
      const canonical = await realpath(cursor)
      if (suffix.length > 0 && !(await stat(cursor)).isDirectory()) {
        throw new Error(`cannot safely resolve path inside the workspace: ${target} (ancestor is not a directory)`)
      }
      return resolve(canonical, ...suffix.reverse())
    } catch (error) {
      if (error?.code !== 'ENOENT' && error?.code !== 'ENOTDIR') {
        throw new Error(`cannot safely resolve path inside the workspace: ${target} (${error?.code || error?.message || 'resolution error'})`)
      }
      // A dangling symlink/junction is not an ordinary "new file": reject it
      // rather than walking past it and letting a later write follow the link.
      let info = null
      try {
        info = await lstat(cursor)
      } catch (statError) {
        if (statError?.code !== 'ENOENT' && statError?.code !== 'ENOTDIR') {
          throw new Error(`cannot safely resolve path inside the workspace: ${target} (${statError?.code || statError?.message || 'lstat error'})`)
        }
      }
      if (info?.isSymbolicLink()) {
        throw new Error(`cannot safely resolve path inside the workspace: ${target} (unresolvable link)`)
      }
      const parent = dirname(cursor)
      if (parent === cursor) {
        throw new Error(`cannot safely resolve path inside the workspace: ${target}`)
      }
      suffix.push(basename(cursor))
      cursor = parent
    }
  }
}

async function resolveWorkspacePath(rawPath, exec, config, { mustExist = false, kind = 'path' } = {}) {
  if (typeof rawPath !== 'string' || rawPath.trim() === '') throw new Error(`${kind} must be a non-empty string`)
  const workspace = sessionWorkspace(exec)
  // A Windows drive/UNC path must not be interpreted as a harmless relative
  // filename when tests or DSH happen to run on POSIX.
  if (process.platform !== 'win32' && (win32.isAbsolute(rawPath) || /^\\\\/u.test(rawPath))) {
    if (config.restrictToWorkspace) throw new Error(`${kind} must stay inside the dsh session workspace: ${workspace}`)
  }
  const target = resolve(isAbsolute(rawPath) ? rawPath : join(workspace, rawPath))
  if (config.restrictToWorkspace) {
    // If the workspace itself cannot be resolved, deny instead of trusting a
    // lexical guess. Realpath also resolves workspace-level links consistently
    // with the target side.
    const canonicalWorkspace = await realpath(workspace).catch((error) => {
      throw new Error(`${kind} cannot resolve the dsh session workspace safely: ${workspace} (${error?.code || error?.message || 'resolution error'})`)
    })
    const canonicalTarget = await canonicalizeForGuard(target)
    if (!isWithin(canonicalWorkspace, canonicalTarget)) {
      throw new Error(`${kind} must stay inside the dsh session workspace: ${workspace}`)
    }
  }
  if (mustExist) {
    const info = await stat(target).catch(() => null)
    if (info === null) throw new Error(`${kind} does not exist: ${target}`)
    if (!info.isFile()) throw new Error(`${kind} must be a regular file: ${target}`)
  }
  return target
}

async function assertWritableTarget(target, allowOverwrite, kind) {
  const info = await stat(target).catch(() => null)
  if (info !== null && !allowOverwrite) {
    throw new Error(`${kind} already exists: ${target} (pass allow_overwrite=true to replace it)`)
  }
  try {
    await mkdir(dirname(target), { recursive: true })
  } catch (error) {
    const code = error?.code
    if (code === 'EACCES' || code === 'EPERM') {
      throw new Error(`${kind} 写入被拒绝：${dirname(target)} (${code})。目标目录权限/ACL 不允许写入——换到工作区内，或运行 diagnose-windows-sandbox-acl 检查。`)
    }
    throw error
  }
}

// ---- bridge / extension helpers --------------------------------------------
function makeClient(config) {
  const bridgeConfig = readBridgeConfig()
  return new SuBridgeClient({ host: config.host, port: config.port, timeoutMs: config.timeoutMs, token: bridgeConfig?.token })
}

/**
 * Report whether the shared token is present and whether the live bridge accepts it.
 * 1.48 起的桥只接受带正确 token 的请求；诊断"只换了一边"靠这一个探针。
 */
async function probeBridgeAuth(config) {
  const bridgeConfig = readBridgeConfig() || {}
  const token = typeof bridgeConfig.token === 'string' ? bridgeConfig.token : ''
  if (token.length < 32) {
    return {
      tokenConfigured: false,
      tokenLength: token.length,
      probe: 'no-token',
      error: 'config.json has no bridge token; call su_install_extension',
    }
  }
  const client = new SuBridgeClient({
    host: config.host,
    port: config.port,
    timeoutMs: Math.min(config.timeoutMs, 5000),
    token,
  })
  try {
    await client.call('ping', {}, { timeoutMs: 5000 })
    return { tokenConfigured: true, tokenLength: token.length, probe: 'ok', error: null }
  } catch (error) {
    return {
      tokenConfigured: true,
      tokenLength: token.length,
      probe: error?.code === 'unauthorized' ? 'unauthorized' : 'unreachable',
      error: error instanceof Error ? error.message : String(error),
    }
  }
}

/** Retry a bridge call a few times so a rebooting/closing SketchUp cannot turn
 *  a transient ECONNRESET into a hard plugin failure. */
async function retryTransient(fn, attempts = 3, delayMs = 800) {
  let last = null
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    try {
      return await fn()
    } catch (error) {
      last = error
      if (attempt < attempts - 1) await new Promise((resolvePromise) => setTimeout(resolvePromise, delayMs))
    }
  }
  throw last
}

async function bundledVersion() {
  return (await readFile(join(PACKAGE_ROOT, 'sketchup', EXTENSION_DIR_NAME, 'VERSION'), 'utf8')).trim()
}

async function extensionState(config) {
  const pluginsDirectory = config.pluginsDirectory || defaultPluginsDirectory()
  const version = await bundledVersion()
  let installedVersion = null
  if (pluginsDirectory) {
    try {
      installedVersion = (await readFile(join(pluginsDirectory, EXTENSION_DIR_NAME, 'VERSION'), 'utf8')).trim()
    } catch {
      installedVersion = null
    }
  }
  return {
    packageVersion: PACKAGE_VERSION,
    bundledVersion: version,
    installedVersion,
    upToDate: installedVersion !== null && installedVersion === version,
    pluginsDirectory,
    extensionDirectory: pluginsDirectory ? join(pluginsDirectory, EXTENSION_DIR_NAME) : null,
    loaderPath: pluginsDirectory ? join(pluginsDirectory, LOADER_NAME) : null,
    dataDirectory: bridgeDataDirectory(),
  }
}

async function ensureSession(config, exec, { fresh = false, installExtension = true, launch = true } = {}) {
  const client = makeClient(config)
  const workspace = sessionWorkspace(exec)
  const previousConfig = readBridgeConfig()
  const existing = sketchupProcesses()
  let install = null
  const before = await extensionStateSafe(config)
  // 配置文件里的 autoInstallExtension 必须真的生效：false = 只检查、不自动装。
  // （显式调用 su_install_extension 仍然会装，这是工具语义。）
  const shouldInstall = installExtension && config.autoInstallExtension !== false
  if (shouldInstall && !before.upToDate) {
    install = await ensureExtension(PACKAGE_ROOT, { pluginsDirectory: before.pluginsDirectory })
  }
  // 端口 + 工作区写进同一份 config；Ruby 侧 Paths 读它。
  await writeBridgeConfig({ port: config.port, host: config.host, workspace, shots: join(workspace, 'shots') })
  // The first ensure may have just created the persistent bridge token.
  client.token = readBridgeConfig()?.token ?? client.token

  let reused = false
  let launched = null
  let ping = await client.ping()
  if (!ping) {
    if (!launch) {
      const detail = existing.length
        ? `SketchUp is open (pid ${existing.map((entry) => entry.pid).join(', ')}) but this instance has no bridge — restart SketchUp so the extension loads, or call su_ensure again with launch enabled.`
        : 'Launch SketchUp with su_ensure (or open it manually; the extension auto-starts the bridge).'
      throw new Error(`SketchUp bridge is not running at ${client.endpoint}. ${detail}`)
    }
    launched = await (async () => {
      const paths = resolveRuntimePaths(config)
      if (!paths.executable) {
        throw new Error(
          'SketchUp executable not found. Set sketchupExecutable in the dsh-sketchup-studio plugin config ' +
            '(or the SU_EXE environment variable).',
        )
      }
      if (!existsSync(paths.executable)) throw new Error(`SketchUp executable does not exist: ${paths.executable}`)
      if (paths.templatePath && !existsSync(paths.templatePath)) {
        throw new Error(`SketchUp startup template does not exist: ${paths.templatePath}`)
      }
      return launchSketchUp({ executable: paths.executable, templatePath: paths.templatePath })
    })()
    ping = await waitForBridge(client, { launchTimeoutMs: config.launchTimeoutMs, signal: exec?.signal })
  } else {
    reused = true
  }

  const info = await retryTransient(() => client.info())
  let setup = null
  if (info.has_model) setup = await retryTransient(() => client.setup({ lengthUnit: config.displayUnit ?? 2 }))
  if (fresh && info.has_model) await client.call('reset', {}, { timeoutMs: 30000 })
  const finalInfo = fresh && info.has_model ? await client.info() : info

  const workspaceSwitched = Boolean(previousConfig?.workspace) && previousConfig.workspace !== workspace
  const note = reused
    ? 'Reused the already-running bridge session.' +
      (workspaceSwitched
        ? ` Bridge config workspace changed: ${previousConfig.workspace} → ${workspace} (last writer wins; tools pass absolute paths, and su_pipeline pins DSH_STUDIO_WORKSPACE per run).`
        : '')
    : existing.length > 0
      ? `Started a new SketchUp instance (pid ${launched?.pid}) because ${existing.length} already-running instance(s) had no bridge. Restart those instances if you want them to host the bridge instead.`
      : `Launched SketchUp (pid ${launched?.pid}) with the configured template.`

  return {
    endpoint: client.endpoint,
    reused,
    launched,
    note,
    existingProcesses: existing,
    install,
    extension: await extensionStateSafe(config),
    setup,
    ping,
    info: finalInfo,
    workspace,
  }
}

// ---- skills -----------------------------------------------------------------
function readSkillDefinition(path) {
  const raw = readFileSync(path, 'utf8')
  const match = /^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/u.exec(raw)
  if (match === null) throw new Error(`su-studio: invalid skill frontmatter at ${path}`)
  const nameMatch = /^name:\s*(.+)$/mu.exec(match[1])
  const descriptionMatch = /^description:\s*(.+)$/mu.exec(match[1])
  if (nameMatch === null || descriptionMatch === null) {
    throw new Error(`su-studio: skill requires name and description at ${path}`)
  }
  return { name: nameMatch[1].trim(), description: descriptionMatch[1].trim(), content: match[2].trim() }
}

function registerSkills(ctx, config) {
  if (!config.registerSkill) return
  for (const [key, root] of Object.entries(SKILL_ROOTS)) {
    const definition = readSkillDefinition(join(root, 'SKILL.md'))
    void key
    ctx.skills.register({
      ...definition,
      source: 'bundled',
      provider: 'dsh-sketchup-studio',
      resourceBase: { kind: 'directory', path: root },
    })
  }
}

// ---- pipeline helpers -------------------------------------------------------
const PIPELINE_ENTRYPOINTS = {
  'tools/cad/dxf_universal.py': 'DXF 通用入口：分类 + 报告 + 3D 网格（先判断再建模）',
  'tools/cad/oda_convert.py': 'ODA File Converter 包装：DWG/DXF 版本转换（不转 ACIS 网格）',
  'tools/cad/dxf_classify.py': 'DXF 图纸类型判断：mesh3d / ortho / semantic / detail',
  'tools/cad/dxf_mesh_import.py': '3DFACE 网格 DXF → mesh JSON / SketchUp 1:1 导入',
  'tools/cad/dxf_ortho.py': 'ortho 多视图 DXF：分视图 + 角色表 + 跨视图尺寸冲突',
  'tools/cad/ortho_to_facade.py': 'ortho 表 → facade 3D 候选（默认只写 JSON，--build --confirm 才建模）',
  'tools/cad/dxf_import.py': 'DXF → 精确几何（实体坐标直读，实测精度 0）',
  'tools/cad/stage_dxf.py': '舞台三视图 DXF → stage JSON（正/侧/俯分区 + 图层映射）',
  'tools/cad/cad_to_plan.py': 'DXF + 图层/颜色映射 → 建筑描述 plan JSON',
  'tools/cad/dxf_probe.py': 'DXF 探测：图层、实体类型、单位、范围',
  'tools/cad/dxf_render.py': 'DXF 渲染成 PNG（先看一眼图纸）',
  'tools/cad/dxf_detail.py': 'DXF 局部细节导出',
  'tools/cad/dxf_draw.py': 'DXF 画成可读的线稿',
  'tools/img/intake_check.py': '图片进件评估：这张图能不能用、缺什么',
  'tools/img/plan_probe.py': '图片量图：墙线检测 / 裁剪放大 / 比例换算',
  'tools/img/extract_plan.py': '图片 → 像素 → 毫米 → plan JSON（单位闸门）',
  'tools/build/preflight.py': '建模前体检：project brief / 来源新鲜度 / 模型尺寸与命名约束',
  'tools/build/audit.py': '建模后盲区体检：悬空 / 干涉 / 对称（v1 顶层 AABB）',
  'tools/audit/mesh_check.py': 'trimesh 网格/三角面体检（退化/重复/边界/非流形/watertight）',
  'tools/audit/mesh_collision.py': 'trimesh+FCL 三角面级精确碰撞（读 audit_mesh.rb 快照）',
  'tools/audit/audit_exact.py': '端到端三角面 audit：桥快照 → FCL 精确碰撞（只读）',
  'tools/build/audit_deep.py': '建模后深度体检 v2：面连通分量 + 构件簇 AABB（需桥在线）',
  'tools/asset/asset_brief.py': '道具/资产 brief：尺寸、许可、来源、procedural/import 决策',
  'tools/asset/asset_import.py': '资产导入：brief 校验 → 计划；--live --confirm 才导入并缩放/落位',
  'tools/render/d5_lite.py': 'D5 Lite CLI：状态检测 / 按当前机位出图（需 D5 Lite 在线）',
  'tools/build/build_from_json.py': 'plan JSON → SketchUp 几何 + 自检（需桥在线）',
  'tools/build/build_facade.py': '立面/门头：facade JSON → 体块 + 开口 + 灯位（需桥在线）',
  'tools/build/check_geometry.py': '逐构件核对世界坐标（需桥在线）',
  'tools/build/diag_joints.py': '墙角/接缝诊断（需桥在线）',
  'tools/build/view_mode.py': '审查视图：平面/结构/分层（需桥在线）',
  'tools/build/derive_dims.py': '从 plan JSON 推导派生尺寸',
  'tools/build/code_standards.py': '规范库：门/窗/楼梯/净高/过道/家具（GB 条文号）',
}

function candidatePythonExecutables(config) {
  const dshHome = process.env.DSH_HOME || ''
  const discovered = []
  if (dshHome) {
    const runtimes = join(dshHome, 'dsh-runtimes')
    try {
      for (const entry of readdirSync(runtimes, { withFileTypes: true })) {
        if (!entry.isDirectory()) continue
        const candidate = join(runtimes, entry.name, 'dependencies', 'python', 'python.exe')
        if (existsSync(candidate)) discovered.push(candidate)
      }
    } catch {
      /* ignore */
    }
  }
  // 插件自带的 .venv 也作为候选：DSH 的数据目录换位置（例如升级后 DSH_HOME 变了）时，
  // dsh-runtimes 可能扫不到，此时优先用自己的环境，而不是系统 python。
  const bundledVenv = join(PACKAGE_ROOT, '.venv', 'Scripts', 'python.exe')
  const candidates = [
    config.pythonExecutable.trim(),
    process.env.DSH_PYTHON,
    process.env.PYTHON,
    ...discovered,
    existsSync(bundledVenv) ? bundledVenv : '',
    'python',
    'py',
  ]
  return candidates.filter((value) => typeof value === 'string' && value.trim() !== '')
}

async function resolvePipelineScript(rawScript) {
  const script = String(rawScript ?? '').replace(/\\/gu, '/').trim()
  if (script === '') throw new Error('script must be a non-empty path relative to pipeline/')
  if (script.includes('..') || isAbsolute(script)) throw new Error('script must be a relative path inside pipeline/')
  const target = resolve(PIPELINE_ROOT, script)
  if (!isWithin(PIPELINE_ROOT, target)) throw new Error('script escapes pipeline/')
  const info = await stat(target).catch(() => null)
  if (info === null || !info.isFile()) throw new Error(`pipeline script not found: ${script}`)
  if (extname(target).toLowerCase() !== '.py') throw new Error('only .py pipeline scripts can be run')
  return target
}

function runProcess(executable, args, { cwd, timeoutMs, env }) {
  return new Promise((resolvePromise) => {
    const started = Date.now()
    const child = spawn(executable, args, { cwd, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
    let stdout = ''
    let stderr = ''
    let timedOut = false
    const timer = setTimeout(() => {
      timedOut = true
      child.kill()
    }, timeoutMs)
    child.stdout.setEncoding('utf8')
    child.stderr.setEncoding('utf8')
    child.stdout.on('data', (chunk) => {
      stdout += chunk
    })
    child.stderr.on('data', (chunk) => {
      stderr += chunk
    })
    child.on('error', (error) => {
      clearTimeout(timer)
      resolvePromise({ code: -1, stdout, stderr: `${stderr}${error.message}`, durationMs: Date.now() - started, spawnError: true })
    })
    child.on('close', (code) => {
      clearTimeout(timer)
      resolvePromise({ code, stdout, stderr, durationMs: Date.now() - started, timedOut })
    })
  })
}

// ---- python dependency probe -------------------------------------------------
// Community guidance for tool interfaces: fail loudly at discovery time instead
// of surprising the agent deep inside a pipeline run. Cached because spawning
// python costs ~100-200 ms and su_status gets called often.
const PY_DEPS_CACHE = new Map()

function probePythonDependencies(python, timeoutMs = 5000) {
  if (!python) return { ok: false, checked: false, numpy: null, pillow: null, error: 'no python interpreter resolved' }
  const cached = PY_DEPS_CACHE.get(python)
  if (cached && Date.now() - cached.at < 5 * 60_000) return cached.value
  const code = "import json, numpy, PIL; print(json.dumps({'numpy': numpy.__version__, 'pillow': PIL.__version__}))"
  let value
  try {
    const result = spawnSync(python, ['-c', code], { encoding: 'utf8', timeout: timeoutMs, windowsHide: true })
    if (result.status === 0) {
      let parsed = {}
      try {
        parsed = JSON.parse((result.stdout || '').trim() || '{}')
      } catch {
        parsed = {}
      }
      value = { ok: true, checked: true, numpy: parsed.numpy ?? null, pillow: parsed.pillow ?? null, error: null }
    } else {
      value = {
        ok: false,
        checked: true,
        numpy: null,
        pillow: null,
        error: String(result.stderr || result.stdout || `exit ${result.status}`).trim().slice(0, 400),
      }
    }
  } catch (error) {
    value = { ok: false, checked: true, numpy: null, pillow: null, error: error instanceof Error ? error.message : String(error) }
  }
  PY_DEPS_CACHE.set(python, { at: Date.now(), value })
  return value
}

// ---- backup retention ---------------------------------------------------------
// 1.46 的 su_run 默认每次跑前都备份 .skp；实测一天能攒 99 个 / 74.9 MB。这里按份数裁剪。
async function pruneBackups(config) {
  const keep = Number.isFinite(config.backupKeep) ? Math.trunc(config.backupKeep) : 40
  const maxBytes = (Number.isFinite(config.backupMaxMb) ? Math.max(0, config.backupMaxMb) : 1024) * 1024 * 1024
  if (keep < 1) return { kept: null, pruned: 0, bytes: 0 }
  const dir = join(bridgeDataDirectory(), 'backups')
  const entries = await readdir(dir, { withFileTypes: true }).catch(() => [])
  const files = []
  for (const entry of entries) {
    if (!entry.isFile() || !entry.name.toLowerCase().endsWith('.skp')) continue
    const path = join(dir, entry.name)
    const info = await stat(path).catch(() => null)
    if (info !== null) files.push({ path, mtime: info.mtimeMs, size: info.size })
  }
  files.sort((a, b) => b.mtime - a.mtime)
  // 先按份数裁，再按总容量裁（从最旧的开始），两个约束都满足才停。
  const keepCount = Math.min(keep, files.length)
  const doomed = files.slice(keep)
  let keptBytes = files.slice(0, keepCount).reduce((sum, file) => sum + file.size, 0)
  if (maxBytes > 0) {
    for (let index = keepCount - 1; index >= 1 && keptBytes > maxBytes; index -= 1) {
      doomed.push(files[index])
      keptBytes -= files[index].size
    }
  }
  let pruned = 0
  let freed = 0
  for (const file of doomed) {
    try {
      await unlink(file.path)
      pruned += 1
      freed += file.size
    } catch {
      /* best effort */
    }
  }
  return { kept: Math.max(0, files.length - pruned), pruned, bytes: freed }
}

// ---- audit output retention ---------------------------------------------------
// 每次 audit_exact 会写一份 ~0.5 MB 的三角形快照，不裁剪就会在会话工作区里越攒越多。
async function pruneAuditDir(dir, keep = 20) {
  const entries = await readdir(dir, { withFileTypes: true }).catch(() => [])
  const files = []
  for (const entry of entries) {
    if (!entry.isFile()) continue
    const path = join(dir, entry.name)
    const info = await stat(path).catch(() => null)
    if (info !== null) files.push({ path, mtime: info.mtimeMs })
  }
  files.sort((a, b) => b.mtime - a.mtime)
  for (const file of files.slice(keep)) {
    await unlink(file.path).catch(() => {})
  }
  return { kept: Math.min(files.length, keep), pruned: Math.max(0, files.length - keep) }
}

// ---- version provenance -------------------------------------------------------
// 这是 1.44.0 宿主 + 1.46.0 扩展的本地重建包，版本号写成 1.46.0 会掩盖混合来源；
// 让 su_status 把来源摊开，避免以后误当作官方 1.46.0 分发。
function provenance() {
  return {
    packageVersion: PACKAGE_VERSION,
    branch: 'local-maintained',
    lineage: '1.44.0 官方基线 → 1.47 本地维护线 → 1.48 安全 → 1.49 运维 → 1.50 诊断与体验 → 1.51 DSH 0.3 适配 → 1.52 发布信息重写 → 1.53 首个开源版本（pipeline 随包 1.53.0）',
    rebuiltFrom: '1.47.0 本地维护包 + 1.48.0 安全更新 + 1.50/1.51 本地改进 + 1.52 发布信息',
    hostTools: '21 个 su_*（含 su_camera / su_texture / su_views / su_undo / su_redo；su_run 的 preview / backup / audit；输出净化；端口诊断）',
    pipelineVersion: '1.53.0（随包发布；脚本实现沿用 1.44 官方基线）',
    notes: [
      '1.48.0：桥接随机 Token 鉴权、请求/连接上限、工作区真实路径与符号链接防逃逸',
      '1.49.0：su_status.auth 诊断、token 轮换、备份容量上限、升级自检脚本',
      '1.50.0：输出 JSON 净化、su_views 四视图、su_undo/su_redo、su_texture preview、错误提示与端口诊断',
      '扩展 5 个 Ruby 文件来自 1.46.0；ops.rb 的本地修正：正交高度、相机存档',
      '1.51.0：manifest 增加 engines.dsh（覆盖 0.1-rc.6 / 0.2 / 0.3-rc.1），适配 DSH 0.3.0-rc.1',
      '1.52.0：重写对外发布信息（locale 卡片文案、详情图与说明、图标、README、package description）',
      '1.53.0：首个公开开源版本：PROVENANCE / SECURITY / CONTRIBUTING / REGRESSION、CI、tests 目录、去本机路径与私有脚本',
      '.venv（numpy / Pillow / trimesh / python-fcl）是 pipeline 与网格体检的首选解释器',
      'vendor/oda 未随包分发，oda_convert.py 需要自行解包 ODA File Converter',
    ],
  }
}

// ---- exact audit -------------------------------------------------------------
// su_run(audit:true) 用：跑完之后做一次三角面级精确碰撞体检（只读）。
async function runExactAudit(config, timeoutMs, workspace) {
  const python = candidatePythonExecutables(config)[0] ?? null
  if (!python) return { ok: false, error: 'no python interpreter found; set pythonExecutable or DSH_PYTHON' }
  const script = join(PIPELINE_ROOT, 'tools', 'audit', 'audit_exact.py')
  // audit_exact 默认把快照/碰撞报告写系统临时目录；显式落到会话工作区，避免权限/清理问题。
  const stamp = new Date().toISOString().replace(/[:.]/gu, '-')
  const auditDir = join(workspace, '.dsh-audit')
  await mkdir(auditDir, { recursive: true })
  const snapshotPath = join(auditDir, `${stamp}-snapshot.json`)
  const reportPath = join(auditDir, `${stamp}-collision.json`)
  const result = await runProcess(
    python,
    [script, '--json', '--snapshot-out', snapshotPath, '--out', reportPath],
    {
      cwd: PIPELINE_ROOT,
      timeoutMs: timeoutMs ?? config.pipelineTimeoutMs,
      env: {
        ...process.env,
        PYTHONIOENCODING: 'utf-8',
        DSH_STUDIO_PORT: String(config.port),
        DSH_STUDIO_HOST: config.host,
      },
    },
  )
  const text = (result.stdout || '').trim()
  await pruneAuditDir(auditDir, 20)
  try {
    return { ok: result.code === 0, workspace: auditDir, ...JSON.parse(text) }
  } catch {
    return {
      ok: false,
      exitCode: result.code,
      error: clip(`${result.stderr || ''}${text}`, 4000) || 'audit_exact returned no JSON',
    }
  }
}

// ---- local toolchain probes --------------------------------------------------
// pipeline.python 只覆盖 DSH 运行时（numpy/Pillow）；网格体检和 ODA 转换用的是
// 插件自己的 .venv 与 vendor/oda，必须单独报，否则 su_status 看起来"都就绪"。
const VENV_PYTHON = join(PACKAGE_ROOT, '.venv', 'Scripts', 'python.exe')

function probeVenvDependencies(timeoutMs = 8000) {
  const cached = PY_DEPS_CACHE.get('venv')
  if (cached && Date.now() - cached.at < 5 * 60_000) return cached.value
  if (!existsSync(VENV_PYTHON)) {
    const value = { ok: false, checked: false, python: VENV_PYTHON, trimesh: null, numpy: null, fcl: null, error: '.venv missing (mesh_check / mesh_collision / audit need it)' }
    PY_DEPS_CACHE.set('venv', { at: Date.now(), value })
    return value
  }
  const code = [
    'import json',
    'try:',
    '    import trimesh, numpy, fcl',
    "    print(json.dumps({'trimesh': trimesh.__version__, 'numpy': numpy.__version__, 'fcl': True}))",
    'except Exception as exc:',
    "    print(json.dumps({'error': f'{type(exc).__name__}: {exc}'}))",
  ].join('\n')
  let value
  try {
    const result = spawnSync(VENV_PYTHON, ['-c', code], { encoding: 'utf8', timeout: timeoutMs, windowsHide: true })
    let parsed = {}
    try {
      parsed = JSON.parse((result.stdout || '').trim() || '{}')
    } catch {
      parsed = {}
    }
    value = result.status === 0 && parsed.error === undefined
      ? { ok: true, checked: true, python: VENV_PYTHON, trimesh: parsed.trimesh ?? null, numpy: parsed.numpy ?? null, fcl: parsed.fcl === true, error: null }
      : { ok: false, checked: true, python: VENV_PYTHON, trimesh: null, numpy: null, fcl: null, error: String(parsed.error ?? result.stderr ?? result.stdout ?? `exit ${result.status}`).trim().slice(0, 400) }
  } catch (error) {
    value = { ok: false, checked: true, python: VENV_PYTHON, trimesh: null, numpy: null, fcl: null, error: error instanceof Error ? error.message : String(error) }
  }
  PY_DEPS_CACHE.set('venv', { at: Date.now(), value })
  return value
}

function probeOdaConverter() {
  const executable = join(PACKAGE_ROOT, 'vendor', 'oda', 'app', 'ODAFileConverter.exe')
  return { present: existsSync(executable), executable, note: 'ODA File Converter 需单独解包到 vendor/oda；缺失时 oda_convert.py 不可用' }
}

// ---- tool factory -----------------------------------------------------------
function createTools(config) {
  const tools = []

  tools.push(defineTool({
    name: 'su_status',
    description: 'Check bridge reachability, active model, extension version and pipeline readiness before anything else.',
    parameters: {},
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          available: { type: 'boolean', required: true },
          endpoint: { type: 'string', required: true },
          bridge: { type: 'json', required: true },
          model: { type: 'json', required: true },
          sketchup: { type: 'json', required: true },
          extension: { type: 'json', required: true },
          pipeline: { type: 'json', required: true },
          hint: { type: 'string', required: true },
          workspaceRoot: { type: 'string', required: true },
          provenance: { type: 'json', required: true },
          auth: { type: 'json', required: true },
          diagnose: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => true,
    async execute(_args, exec) {
      const client = makeClient(config)
      const ping = await client.ping()
      let info = null
      if (ping !== null) {
        try {
          info = await client.info()
        } catch {
          info = null
        }
      }
      const processes = sketchupProcesses()
      const runtime = resolveRuntimePaths(config)
      const python = candidatePythonExecutables(config)[0] ?? null
      const auth = await probeBridgeAuth(config)
      const [portListening, readyFile] = await Promise.all([
        probePort(config.host, config.port),
        readReadyFile(),
      ])
      const diagnose = {
        port: config.port,
        host: config.host,
        portListening,
        processes,
        ready: readyFile,
        lastBridgeVersion: readyFile.ready?.extension_version ?? readyFile.ready?.version ?? null,
      }
      const hint = ping !== null
        ? 'Bridge reachable; SketchUp can be driven now.'
        : auth.probe === 'unauthorized'
          ? 'The bridge is listening but rejected our token: the DSH host and the SketchUp extension are on different versions/tokens. Restart SketchUp (or call su_install_extension), then retry.'
          : auth.probe === 'no-token'
            ? 'No bridge token in config.json yet. Call su_install_extension to write one, then restart SketchUp.'
            : processes.length > 0
              ? `SketchUp is open (pid ${processes.map((entry) => entry.pid).join(', ')}) but this instance has no bridge. If it is on the welcome/login screen, open or create a model first; otherwise restart it so the DSH Studio extension loads, then call su_status again (or call su_ensure to start a bridge-capable instance).`
              : !runtime.executable
                ? `SketchUp executable not found. Set sketchupExecutable in the plugin config, then call su_ensure. Probed: ${runtime.candidates.executables.join(' | ')}`
                : 'SketchUp is not running. Call su_ensure to install/update the extension and launch it.'
      return {
        available: ping !== null,
        endpoint: client.endpoint,
        bridge: ping,
        auth,
        model: info?.model ?? null,
        sketchup: {
          executable: runtime.executable,
          executableSource: runtime.executableSource,
          templatePath: runtime.templatePath,
          templateSource: runtime.templateSource,
          processes,
          ...(runtime.executable ? {} : { candidates: runtime.candidates }),
        },
        extension: await extensionStateSafe(config),
        pipeline: {
          root: PIPELINE_ROOT,
          entries: Object.keys(PIPELINE_ENTRYPOINTS).length,
          python,
          pythonSource: config.pythonExecutable.trim() ? 'config' : python ? 'auto-detected' : 'missing',
          dependencies: python
            ? probePythonDependencies(python)
            : { ok: false, checked: false, numpy: null, pillow: null, error: 'no python interpreter resolved' },
          venv: probeVenvDependencies(),
          oda: probeOdaConverter(),
        },
        hint,
        diagnose,
        workspaceRoot: sessionWorkspace(exec),
        provenance: provenance(),
      }
    },
  }))

  tools.push(defineTool({
    name: 'su_install_extension',
    description: 'Install the bundled SketchUp extension into the Plugins folder and refresh config.json. Restart SketchUp after installing or rotating the token.',
    parameters: {
      force: { type: 'boolean', description: 'Reinstall even when the installed version already matches. Defaults to false.' },
      rotate_token: { type: 'boolean', description: 'Generate a new bridge token and write it to config.json. Restart SketchUp afterwards (the running bridge keeps the old token).' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          installed: { type: 'boolean', required: true },
          version: { type: 'string', required: true },
          previousVersion: { type: 'json', required: true },
          pluginsDirectory: { type: 'string', required: true },
          loaderPath: { type: 'string', required: true },
          configPath: { type: 'string', required: true },
          legacy: { type: 'json', required: true },
          contentChanged: { type: 'boolean', required: true },
          tokenRotated: { type: 'boolean', required: true },
          note: { type: 'string', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args, exec) {
      const workspace = sessionWorkspace(exec)
      const rotateToken = args.rotate_token === true
      const configPath = await writeBridgeConfig({
        port: config.port,
        host: config.host,
        workspace,
        shots: join(workspace, 'shots'),
        rotateToken,
      })
      const result = await ensureExtension(PACKAGE_ROOT, {
        pluginsDirectory: config.pluginsDirectory || defaultPluginsDirectory(),
        force: args.force === true,
      })
      return {
        installed: result.installed,
        version: result.version,
        previousVersion: result.previousVersion,
        pluginsDirectory: result.pluginsDirectory,
        loaderPath: result.loaderPath,
        configPath,
        legacy: result.legacy ?? { disabled: false, loader: null },
        contentChanged: result.contentChanged === true,
        tokenRotated: rotateToken,
        note: rotateToken
          ? 'New bridge token written. Restart SketchUp now: the running instance still uses the old token, so tool calls will fail with unauthorized until it reloads.'
          : result.installed
            ? 'Extension files written. Restart SketchUp if it is open; the bridge then starts automatically.'
            : 'Installed version already matches the bundled extension.',
      }
    },
  }))

  tools.push(defineTool({
    name: 'su_ensure',
    description: 'Bring up a bridged SketchUp session: install extension, write config, reuse a running bridge, or launch SketchUp and wait. Call before modeling.',
    parameters: {
      fresh: { type: 'boolean', description: 'Reset the active document to an empty model after connecting (destructive; only with explicit intent).' },
      install_extension: { type: 'boolean', description: 'Install/update the bundled extension before connecting. Defaults to true.' },
      launch: { type: 'boolean', description: 'Launch SketchUp when the bridge is not running. Defaults to true.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          endpoint: { type: 'string', required: true },
          reused: { type: 'boolean', required: true },
          launched: { type: 'json', required: true },
          note: { type: 'string', required: true },
          existingProcesses: { type: 'json', required: true },
          install: { type: 'json', required: true },
          extension: { type: 'json', required: true },
          setup: { type: 'json', required: true },
          ping: { type: 'json', required: true },
          info: { type: 'json', required: true },
          workspace: { type: 'string', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args, exec) {
      try {
        return await ensureSession(config, exec, {
          fresh: args.fresh === true,
          installExtension: args.install_extension !== false,
          launch: args.launch !== false,
        })
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error)
        if (/ENOENT.*(VERSION|package\.json)|Cannot find module/i.test(message)) {
          throw new Error(`${message}\n[fix] 插件文件不完整（缺 sketchup/dsh_su_studio/VERSION 或 package.json）。先 install_bundle 重新安装插件，再 su_ensure。`)
        }
        throw error
      }
    },
  }))

  tools.push(defineTool({
    name: 'su_run',
    description: 'Run a Ruby task script in the live SketchUp session as one undoable operation.',
    parameters: {
      script: { type: 'string', required: true, description: 'Absolute path (or workspace-relative) to a .rb script inside the dsh workspace; require su_kit (metric helpers) or su_parts (wall/slab/stair library); set $dsh_result (JSON-safe) for evidence.' },
      args: { type: 'json', description: 'Optional hash of arguments exposed to the script as $ARGS (string keys/values).' },
      preview: { type: 'boolean', description: 'Dry-run: execute the script, then undo the whole operation immediately.' },
      backup: { type: 'boolean', description: 'Copy the current model to dsh-su-studio/backups before running. Defaults to true (extension 1.46+); old backups are pruned to backupKeep.' },
      audit: { type: 'boolean', description: 'After a successful run, run the exact triangle audit (audit_exact.py) and return its summary. Needs the plugin .venv with trimesh + python-fcl.' },
      timeout_ms: { type: 'integer', description: 'Bridge timeout in milliseconds; defaults to the plugin timeoutMs.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          script: { type: 'string', required: true },
          elapsedMs: { type: 'number', required: true },
          result: { type: 'json', required: true },
          changed: { type: 'json', required: true },
          countsAfter: { type: 'json', required: true },
          output: { type: 'string', required: true },
          preview: { type: 'boolean', required: true },
          previewNote: { type: 'json', required: true },
          backup: { type: 'json', required: true },
          audit: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args, exec) {
      const script = await resolveWorkspacePath(args.script, exec, config, { mustExist: true, kind: 'script' })
      if (extname(script).toLowerCase() !== '.rb') throw new Error('script must end in .rb')
      const client = makeClient(config)
      const response = await client.run(script, args.args ?? {}, {
        timeoutMs: args.timeout_ms ?? config.timeoutMs,
        preview: args.preview === true,
        ...(typeof args.backup === 'boolean' ? { backup: args.backup } : {}),
      })
      let backup = response.backup ?? null
      if (backup !== null && typeof backup === 'object' && typeof backup.path === 'string') {
        const retention = await pruneBackups(config)
        backup = { ...backup, retained: retention.kept, pruned: retention.pruned }
      }
      let audit = null
      if (args.audit === true && response.preview !== true) {
        audit = await runExactAudit(config, args.timeout_ms ?? config.pipelineTimeoutMs, sessionWorkspace(exec))
      }
      return {
        script,
        elapsedMs: typeof response.elapsed_ms === 'number' ? response.elapsed_ms : 0,
        result: response.result ?? null,
        changed: response.changed ?? null,
        countsAfter: response.counts_after ?? null,
        output: clip(response.output ?? '', config.maxOutputChars),
        preview: response.preview === true,
        previewNote: response.preview_note ?? null,
        backup,
        audit,
      }
    },
  }))

  tools.push(defineTool({
    name: 'su_eval',
    description: 'Evaluate a Ruby snippet in the live SketchUp session and return $dsh_result with change evidence.',
    parameters: {
      code: { type: 'string', required: true, description: 'Ruby code executed at SketchUp top level. Assign $dsh_result to return data.' },
      preview: { type: 'boolean', description: 'Dry-run: execute, then undo immediately. Defaults to false.' },
      op_name: { type: 'string', description: 'Name shown in SketchUp\'s undo menu.' },
      timeout_ms: { type: 'integer', description: 'Bridge timeout in milliseconds; defaults to the plugin timeoutMs.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          elapsedMs: { type: 'number', required: true },
          result: { type: 'json', required: true },
          changed: { type: 'json', required: true },
          countsAfter: { type: 'json', required: true },
          output: { type: 'string', required: true },
          preview: { type: 'json', required: true },
          previewNote: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      if (args.code.trim() === '') throw new Error('code must not be empty')
      const client = makeClient(config)
      const response = await client.eval(args.code, {
        timeoutMs: args.timeout_ms ?? config.timeoutMs,
        preview: args.preview === true,
        opName: args.op_name ?? 'DSH eval',
      })
      return {
        elapsedMs: typeof response.ms === 'number' ? response.ms : 0,
        result: response.result ?? null,
        changed: response.changed ?? null,
        countsAfter: response.counts_after ?? null,
        output: clip(response.output ?? '', config.maxOutputChars),
        preview: args.preview === true,
        previewNote: response.preview_undo ?? null,
      }
    },
  }))

  tools.push(defineTool({
    name: 'su_save',
    description: 'Save the active document as a .skp inside the workspace.',
    parameters: {
      output_path: { type: 'string', required: true, description: 'New .skp path (workspace-relative or absolute inside the workspace).' },
      allow_overwrite: { type: 'boolean', description: 'Allow replacing an existing .skp. Defaults to false.' },
      timeout_ms: { type: 'integer', description: 'Bridge timeout in milliseconds.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          path: { type: 'string', required: true },
          bytes: { type: 'integer', required: true },
          saved: { type: 'boolean', required: true },
          title: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args, exec) {
      const target = await resolveWorkspacePath(args.output_path, exec, config, { kind: 'output_path' })
      if (extname(target).toLowerCase() !== '.skp') throw new Error('output_path must end in .skp')
      await assertWritableTarget(target, args.allow_overwrite === true, 'output_path')
      const client = makeClient(config)
      const response = await client.save(target, {
        overwrite: true,
        timeoutMs: args.timeout_ms ?? config.timeoutMs,
      })
      const info = await stat(target).catch(() => null)
      return {
        path: target,
        bytes: info?.size ?? 0,
        saved: response.saved === true && info !== null,
        title: response.title ?? null,
      }
    },
  }))

  tools.push(defineTool({
    name: 'su_capture',
    description: 'Write a PNG screenshot of the active viewport; inspect it with read_image.',
    parameters: {
      output_path: { type: 'string', required: true, description: 'New .png path inside the workspace.' },
      width: { type: 'integer', description: 'Image width in pixels; defaults to 1600.' },
      height: { type: 'integer', description: 'Image height in pixels; defaults to 1100.' },
      zoom: { type: 'boolean', description: 'Zoom-extents before capture. Defaults to true.' },
      render_mode: { type: 'integer', enum: [0, 1, 2], description: 'SketchUp 2026 render mode: 0 wireframe / 1 monochrome (no material colour) / 2 shaded+textured. Omit to keep the current mode; pass 2 to verify materials.' },
      allow_overwrite: { type: 'boolean', description: 'Allow replacing an existing image. Defaults to false.' },
      timeout_ms: { type: 'integer', description: 'Bridge timeout in milliseconds.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          imagePath: { type: 'string', required: true },
          bytes: { type: 'integer', required: true },
          width: { type: 'integer', required: true },
          height: { type: 'integer', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args, exec) {
      const target = await resolveWorkspacePath(args.output_path, exec, config, { kind: 'output_path' })
      if (!['.png', '.jpg', '.jpeg'].includes(extname(target).toLowerCase())) {
        throw new Error('output_path must end in .png, .jpg or .jpeg')
      }
      await assertWritableTarget(target, args.allow_overwrite === true, 'output_path')
      const client = makeClient(config)
      const width = args.width ?? 1600
      const height = args.height ?? 1100
      await client.capture(target, {
        width,
        height,
        zoom: args.zoom !== false,
        renderMode: Number.isInteger(args.render_mode) ? args.render_mode : null,
        timeoutMs: args.timeout_ms ?? config.timeoutMs,
      })
      const info = await stat(target).catch(() => null)
      return { imagePath: target, bytes: info?.size ?? 0, width, height }
    },
  }))

  tools.push(defineTool({
    name: 'su_stop',
    description: 'Quit the SketchUp session that owns the bridge (auto-saves to the bridge data folder).',
    parameters: {
      wait_ms: { type: 'integer', description: 'Milliseconds to wait for the port to close; defaults to 25000.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          closed: { type: 'boolean', required: true },
          alreadyStopped: { type: 'boolean', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const client = makeClient(config)
      let reachable = false
      try {
        await client.call('ping', {}, { timeoutMs: 2000 })
        reachable = true
      } catch (error) {
        // 以前这里用 alive()，它把 unauthorized 也吞成 false，于是"改了 token 没重启"
        // 会被误报成 alreadyStopped。这里必须把 token 不匹配单独暴露出来。
        if (error?.code === 'unauthorized') {
          throw new Error(`su_stop: the bridge rejected the current token (${error.message}). The running SketchUp still uses an old token — close SketchUp manually, then su_ensure.`)
        }
      }
      if (!reachable) return { closed: true, alreadyStopped: true }
      const quit = await client.quit()
      if (quit && quit.quitting === false) {
        throw new Error(`su_stop: quit failed (${quit.error ?? 'unknown error'}); close SketchUp manually.`)
      }
      const closed = await waitForBridgeClosed(client, { waitMs: args.wait_ms ?? 25000 })
      // 只返回 schema 里声明过的字段：DSH 对工具输出做 additionalProperties:false
      // 校验，多带一个 `quit` 就会整次调用报 INVALID_TOOL_OUTPUT（旧 dsh-su 的坑）。
      return { closed, alreadyStopped: false }
    },
  }))

  tools.push(defineTool({
    name: 'su_history',
    description: 'Inspect the undo stack, or undo/redo N steps and report what actually changed.',
    parameters: {
      action: { type: 'string', enum: ['list', 'undo', 'redo'], description: 'Defaults to list.' },
      count: { type: 'integer', description: 'Steps for undo/redo; defaults to 1 (capped at 20).' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          action: { type: 'string', required: true },
          result: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const client = makeClient(config)
      const action = args.action ?? 'list'
      if (action === 'undo') return { action, result: await client.undo(args.count ?? 1) }
      if (action === 'redo') return { action, result: await client.redo(args.count ?? 1) }
      return { action: 'list', result: await client.history() }
    },
  }))

  tools.push(defineTool({
    name: 'su_measure',
    description: 'Distance between two world points in millimetres.',
    parameters: {
      from: { type: 'json', required: true, description: '[x, y, z] in millimetres.' },
      to: { type: 'json', required: true, description: '[x, y, z] in millimetres.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          distanceMm: { type: 'number', required: true },
          deltaMm: { type: 'json', required: true },
          from: { type: 'json', required: true },
          to: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      if (!Array.isArray(args.from) || !Array.isArray(args.to)) throw new Error('from/to must be [x,y,z] arrays')
      const client = makeClient(config)
      const response = await client.measure(args.from, args.to)
      return {
        distanceMm: response.distance_mm ?? 0,
        deltaMm: response.delta_mm ?? null,
        from: response.from_mm ?? args.from,
        to: response.to_mm ?? args.to,
      }
    },
  }))

  tools.push(defineTool({
    name: 'su_focus',
    description: 'Aim the camera at entities (by id) or the whole model.',
    parameters: {
      ids: { type: 'json', description: 'Array of entityIDs. Omit to zoom-extents on the whole model.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          focused: { type: 'json', required: true },
          bboxMm: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const ids = Array.isArray(args.ids) ? args.ids.map((value) => Number(value)).filter(Number.isFinite) : null
      const client = makeClient(config)
      const response = await client.focus(ids)
      return { focused: response.focused ?? null, bboxMm: response.bbox_mm ?? null }
    },
  }))

  tools.push(defineTool({
    name: 'su_entities',
    description: 'List, select or erase top-level entities by entityID.',
    parameters: {
      action: { type: 'string', enum: ['list', 'select', 'erase'], description: 'Defaults to list.' },
      ids: { type: 'json', description: 'Array of entityIDs for select/erase.' },
      all: { type: 'boolean', description: 'erase only: clear the whole model.' },
      confirm: { type: 'boolean', description: 'erase all only: must be true.' },
      scope: { type: 'string', enum: ['top', 'all', 'faces', 'edges', 'selection'], description: 'list only; defaults to top.' },
      limit: { type: 'integer', description: 'list only; defaults to 40.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          action: { type: 'string', required: true },
          result: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const client = makeClient(config)
      const action = args.action ?? 'list'
      if (action === 'list') {
        const response = await client.call('info', {
          scope: args.scope ?? 'top',
          limit: args.limit ?? 40,
        })
        return { action, result: response.result ?? {} }
      }
      const ids = Array.isArray(args.ids) ? args.ids.map((value) => Number(value)).filter(Number.isFinite) : null
      if (action === 'select') {
        if (!ids || ids.length === 0) throw new Error('select needs a non-empty ids array')
        return { action, result: await client.select(ids) }
      }
      if (args.all === true) {
        if (args.confirm !== true) throw new Error('erase all requires confirm=true')
        return { action, result: await client.erase({ all: true, confirm: true }) }
      }
      if (!ids || ids.length === 0) throw new Error('erase needs ids (or all=true + confirm=true)')
      return { action, result: await client.erase({ ids }) }
    },
  }))

  tools.push(defineTool({
    name: 'su_import',
    description: 'Import a model/component file (already in the workspace) into the active document.',
    parameters: {
      path: { type: 'string', required: true, description: 'Workspace-relative or absolute path of the file to import.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          imported: { type: 'boolean', required: true },
          path: { type: 'string', required: true },
          entitiesAfter: { type: 'json', required: true },
          newTopLevel: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args, exec) {
      const target = await resolveWorkspacePath(args.path, exec, config, { mustExist: true, kind: 'path' })
      const client = makeClient(config)
      const response = await client.importFile(target)
      return {
        imported: response.imported === true,
        path: response.path ?? target,
        entitiesAfter: response.entities_after ?? null,
        newTopLevel: response.new_top_level ?? null,
      }
    },
  }))

  tools.push(defineTool({
    name: 'su_export',
    description: 'Export the active document to another format inside the workspace.',
    parameters: {
      path: { type: 'string', required: true, description: 'Target path with an extension, inside the workspace.' },
      allow_overwrite: { type: 'boolean', description: 'Allow replacing an existing file. Defaults to false.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          exported: { type: 'boolean', required: true },
          path: { type: 'string', required: true },
          bytes: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args, exec) {
      const target = await resolveWorkspacePath(args.path, exec, config, { kind: 'output_path' })
      if (extname(target) === '') throw new Error('path needs an extension, e.g. model.dae')
      await assertWritableTarget(target, args.allow_overwrite === true, 'output_path')
      const client = makeClient(config)
      const response = await client.exportFile(target)
      return { exported: response.exported === true, path: response.path ?? target, bytes: response.bytes ?? null }
    },
  }))

  tools.push(defineTool({
    name: 'su_preflight',
    description: 'Run the project-brief preflight gate (read-only).',
    parameters: {
      brief: { type: 'string', description: 'Path to project_brief.json; defaults to project_brief.json in the workspace.' },
      no_live: { type: 'boolean', description: 'Only check brief/source files, do not read SketchUp.' },
      model_json: { type: 'string', description: 'Offline model snapshot (status + info) instead of live.' },
      timeout_ms: { type: 'integer', description: 'Milliseconds; defaults to pipelineTimeoutMs.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          overall: { type: 'string', required: true },
          brief: { type: 'string', required: true },
          checks: { type: 'json', required: true },
          warnings: { type: 'json', required: true },
          report: { type: 'json', required: true },
          exitCode: { type: 'integer', required: true },
          stdout: { type: 'string', required: true },
          stderr: { type: 'string', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args, exec) {
      const python = candidatePythonExecutables(config)[0] ?? null
      if (!python) throw new Error('no python interpreter found; set pythonExecutable in the plugin config or DSH_PYTHON')
      const briefPath = await resolveWorkspacePath(
        args.brief ?? 'project_brief.json', exec, config, { mustExist: true, kind: 'path' })
      const pyArgs = [join(PIPELINE_ROOT, 'tools', 'build', 'preflight.py'), '--brief', briefPath, '--json']
      if (args.model_json) {
        const modelPath = await resolveWorkspacePath(args.model_json, exec, config,
          { mustExist: true, kind: 'path' })
        pyArgs.push('--model-json', modelPath)
      } else if (args.no_live) {
        pyArgs.push('--no-live')
      } else {
        pyArgs.push('--live')
      }
      const workspace = sessionWorkspace(exec)
      const result = await runProcess(python, pyArgs, {
        cwd: workspace,
        timeoutMs: args.timeout_ms ?? config.pipelineTimeoutMs,
        env: {
          ...process.env,
          PYTHONIOENCODING: 'utf-8',
          DSH_STUDIO_PORT: String(config.port),
          DSH_STUDIO_HOST: config.host,
          DSH_STUDIO_WORKSPACE: workspace,
          DSH_STUDIO_SHOTS: join(workspace, 'shots'),
        },
      })
      let report = null
      try {
        report = JSON.parse(result.stdout)
      } catch {
        throw new Error(`su_preflight: could not parse report (exit ${result.code})\n${clip(result.stderr, 4000)}`)
      }
      return {
        overall: String(report.overall ?? 'fail'),
        brief: briefPath,
        checks: report.checks ?? [],
        warnings: report.warnings ?? [],
        report,
        exitCode: result.code,
        stdout: clip(result.stdout, config.maxOutputChars),
        stderr: clip(result.stderr, config.maxOutputChars),
      }
    },
  }))

  tools.push(defineTool({
    name: 'su_pipeline',
    description: 'Run a bundled drawing->model pipeline script, or list the entry scripts and the Python used.',
    parameters: {
      action: { type: 'string', enum: ['list', 'run'], description: 'Defaults to list.' },
      script: { type: 'string', description: 'Path relative to the bundled pipeline/ directory, e.g. tools/cad/dxf_import.py.' },
      args: { type: 'json', description: 'Array of CLI arguments passed to the script verbatim.' },
      timeout_ms: { type: 'integer', description: 'Milliseconds; defaults to pipelineTimeoutMs (10 min).' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          action: { type: 'string', required: true },
          python: { type: 'json', required: true },
          pipelineRoot: { type: 'string', required: true },
          entries: { type: 'json', required: true },
          script: { type: 'json', required: true },
          args: { type: 'json', required: true },
          exitCode: { type: 'json', required: true },
          durationMs: { type: 'json', required: true },
          timedOut: { type: 'json', required: true },
          stdout: { type: 'json', required: true },
          stderr: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args, exec) {
      const python = candidatePythonExecutables(config)[0] ?? null
      if ((args.action ?? 'list') === 'list') {
        return {
          action: 'list',
          python,
          pipelineRoot: PIPELINE_ROOT,
          entries: PIPELINE_ENTRYPOINTS,
          script: null, args: null, exitCode: null, durationMs: null,
          timedOut: null, stdout: null, stderr: null,
        }
      }
      if (!python) {
        throw new Error('no python interpreter found; set pythonExecutable in the plugin config or DSH_PYTHON')
      }
      const script = await resolvePipelineScript(args.script)
      const scriptArgs = Array.isArray(args.args) ? args.args.map((value) => String(value)) : []
      const workspace = sessionWorkspace(exec)
      const result = await runProcess(python, [script, ...scriptArgs], {
        cwd: workspace,
        timeoutMs: args.timeout_ms ?? config.pipelineTimeoutMs,
        env: {
          ...process.env,
          PYTHONIOENCODING: 'utf-8',
          DSH_STUDIO_PORT: String(config.port),
          DSH_STUDIO_HOST: config.host,
          DSH_STUDIO_WORKSPACE: workspace,
          DSH_STUDIO_SHOTS: join(workspace, 'shots'),
        },
      })
      let stderrText = result.stderr
      if (/ModuleNotFoundError|ImportError/u.test(stderrText)) {
        stderrText += `\n[hint] ${python} 缺少依赖；su_status.pipeline.dependencies 会显示 numpy / Pillow 是否可用。`
      }
      return {
        action: 'run',
        python,
        pipelineRoot: PIPELINE_ROOT,
        entries: null,
        script: relative(PIPELINE_ROOT, script).replace(/\\/gu, '/'),
        args: scriptArgs,
        exitCode: result.code,
        durationMs: result.durationMs,
        timedOut: result.timedOut ?? false,
        stdout: clip(result.stdout, config.maxOutputChars),
        stderr: clip(stderrText, config.maxOutputChars),
      }
    },
  }))

  tools.push(defineTool({
    name: 'su_camera',
    description: 'Get, set, save or restore the camera in millimetres, or switch to a safe front view.',
    parameters: {
      action: { type: 'string', enum: ['get', 'set', 'front', 'save', 'restore'], description: 'get (default), set, front, save, restore.' },
      eye: { type: 'json', description: 'Eye position [x,y,z] in millimetres.' },
      target: { type: 'json', description: 'Target position [x,y,z] in millimetres.' },
      up: { type: 'json', description: 'Up vector [x,y,z]; defaults to +Z.' },
      fov: { type: 'number', description: 'Field of view in degrees; defaults to 55.' },
      perspective: { type: 'boolean', description: 'Perspective camera; defaults to true.' },
      name: { type: 'string', description: 'Named camera for save/restore; defaults to default.' },
      timeout_ms: { type: 'integer', description: 'Bridge timeout in milliseconds.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          action: { type: 'string', required: true },
          name: { type: 'json', required: true },
          camera: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const client = makeClient(config)
      const params = { mode: args.action ?? 'get' }
      for (const key of ['eye', 'target', 'up']) {
        if (Array.isArray(args[key])) params[key] = args[key].map((value) => Number(value))
      }
      if (typeof args.fov === 'number') params.fov = args.fov
      if (typeof args.perspective === 'boolean') params.perspective = args.perspective
      if (typeof args.name === 'string' && args.name.length > 0) params.name = args.name
      const response = await client.camera(params, { timeoutMs: args.timeout_ms ?? config.timeoutMs })
      return {
        action: typeof response.action === 'string' ? response.action : (args.action ?? 'get'),
        name: response.name ?? null,
        camera: response.camera ?? null,
      }
    },
  }))

  tools.push(defineTool({
    name: 'su_texture',
    description: 'Inspect or re-project face UVs without touching geometry, camera or materials.',
    parameters: {
      action: { type: 'string', enum: ['list', 'apply'], description: 'list (default) or apply.' },
      group: { type: 'string', description: 'Only faces whose path contains this group name.' },
      ids: { type: 'json', description: 'Optional array of face entityIDs to limit the scope.' },
      material: { type: 'string', description: 'Material to apply; defaults to each face material.' },
      u_axis: { type: 'json', description: 'World-space U axis [x,y,z]; defaults to projected X.' },
      v_axis: { type: 'json', description: 'World-space V axis [x,y,z]; defaults to normal x U.' },
      rotation_deg: { type: 'number', description: 'Rotate UV coordinates around the face center.' },
      flip_u: { type: 'boolean', description: 'Mirror U.' },
      flip_v: { type: 'boolean', description: 'Mirror V.' },
      max: { type: 'integer', description: 'Max faces to inspect; defaults to 500.' },
      preview: { type: 'boolean', description: 'apply only: compute the UVs, then undo, leaving the model unchanged. Use it to check the result first.' },
      timeout_ms: { type: 'integer', description: 'Bridge timeout in milliseconds.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          action: { type: 'string', required: true },
          result: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const client = makeClient(config)
      const action = args.action ?? 'list'
      const params = { mode: action }
      if (typeof args.group === 'string' && args.group.length > 0) params.group = args.group
      if (Array.isArray(args.ids)) {
        const ids = args.ids.map((value) => Number(value)).filter(Number.isFinite)
        if (ids.length > 0) params.ids = ids
      }
      if (typeof args.material === 'string' && args.material.length > 0) params.material = args.material
      for (const key of ['u_axis', 'v_axis']) {
        if (Array.isArray(args[key])) params[key] = args[key].map((value) => Number(value))
      }
      if (typeof args.rotation_deg === 'number') params.rotation_deg = args.rotation_deg
      if (args.flip_u === true) params.flip_u = true
      if (args.flip_v === true) params.flip_v = true
      if (Number.isFinite(args.max)) params.max = Math.trunc(args.max)
      if (args.preview === true) params.preview = true
      const response = await client.texture(params, { timeoutMs: args.timeout_ms ?? config.timeoutMs })
      return { action, result: response }
    },
  }))

  tools.push(defineTool({
    name: 'su_views',
    description: 'Render front/top/side/iso views of the whole model, then restore the original camera.',
    parameters: {
      output_dir: { type: 'string', description: 'Workspace-relative directory for the PNGs; defaults to shots.' },
      views: { type: 'json', description: 'Array of views: front, top, side, iso. Defaults to all four.' },
      width: { type: 'integer', description: 'Image width; defaults to 1280.' },
      height: { type: 'integer', description: 'Image height; defaults to 960.' },
      render_mode: { type: 'integer', enum: [0, 1, 2], description: 'SketchUp 2026 render mode: 0 wireframe / 1 monochrome / 2 shaded+textured.' },
      allow_overwrite: { type: 'boolean', description: 'Replace existing PNGs. Defaults to true.' },
      timeout_ms: { type: 'integer', description: 'Bridge timeout in milliseconds.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          images: { type: 'json', required: true },
          cameraRestored: { type: 'boolean', required: true },
          bboxMm: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args, exec) {
      const client = makeClient(config)
      const timeoutMs = args.timeout_ms ?? config.timeoutMs
      const info = await client.info()
      let bbox = null
      if (info?.model_bbox && Array.isArray(info.model_bbox.size_mm)) {
        bbox = { min: info.model_bbox.min_mm.map(Number), size: info.model_bbox.size_mm.map(Number) }
      } else if (info?.model?.bounds_m && Array.isArray(info.model.bounds_m.size)) {
        bbox = {
          min: info.model.bounds_m.min.map((v) => Number(v) * 1000),
          size: info.model.bounds_m.size.map((v) => Number(v) * 1000),
        }
      }
      if (!bbox) throw new Error('cannot read the model bounding box (empty model? call su_ensure first)')
      const center = bbox.min.map((value, index) => value + bbox.size[index] / 2)
      const distance = Math.max(bbox.size[0], bbox.size[1], bbox.size[2], 1000) * 1.8
      const presets = {
        front: { eye: [center[0], center[1] - distance, center[2]], up: [0, 0, 1] },
        side: { eye: [center[0] + distance, center[1], center[2]], up: [0, 0, 1] },
        top: { eye: [center[0], center[1], center[2] + distance], up: [0, 1, 0] },
        iso: { eye: [center[0] + distance * 0.7, center[1] - distance * 0.7, center[2] + distance * 0.5], up: [0, 0, 1] },
      }
      const requested = Array.isArray(args.views) && args.views.length > 0
        ? args.views.map((value) => String(value).toLowerCase())
        : ['front', 'top', 'side', 'iso']
      for (const view of requested) {
        if (!presets[view]) throw new Error(`unknown view "${view}" (front | top | side | iso)`)
      }
      const before = await client.camera({ mode: 'get' }, { timeoutMs })
      const original = before?.camera ?? null
      const dir = await resolveWorkspacePath(args.output_dir ?? 'shots', exec, config, { kind: 'output_dir' })
      await mkdir(dir, { recursive: true })
      const stamp = new Date().toISOString().replace(/[:.]/gu, '-')
      const images = []
      for (const view of requested) {
        const preset = presets[view]
        await client.camera({ mode: 'set', eye: preset.eye, target: center, up: preset.up, fov: 45 }, { timeoutMs })
        const path = join(dir, `${stamp}-${view}.png`)
        const response = await client.capture(path, {
          width: args.width ?? 1280,
          height: args.height ?? 960,
          zoom: false,
          renderMode: Number.isInteger(args.render_mode) ? args.render_mode : null,
          timeoutMs,
        })
        const infoAfter = await stat(path).catch(() => null)
        images.push({ view, path, bytes: infoAfter?.size ?? response?.bytes ?? 0 })
      }
      let cameraRestored = false
      if (original && Array.isArray(original.eye_mm) && Array.isArray(original.target_mm)) {
        await client.camera({
          mode: 'set',
          eye: original.eye_mm,
          target: original.target_mm,
          up: original.up,
          fov: original.fov ?? 45,
        }, { timeoutMs })
        cameraRestored = true
      }
      return { images, cameraRestored, bboxMm: { min: bbox.min, size: bbox.size } }
    },
  }))

  tools.push(defineTool({
    name: 'su_undo',
    description: 'Undo the last N SketchUp operations and report the real delta.',
    parameters: {
      count: { type: 'integer', description: 'How many steps to undo; defaults to 1.' },
      timeout_ms: { type: 'integer', description: 'Bridge timeout in milliseconds.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          action: { type: 'string', required: true },
          requested: { type: 'integer', required: true },
          result: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const client = makeClient(config)
      const count = Math.max(1, Math.min(20, Math.trunc(Number(args.count) || 1)))
      const result = await client.undo(count, { timeoutMs: args.timeout_ms ?? config.timeoutMs })
      return { action: 'undo', requested: count, result }
    },
  }))

  tools.push(defineTool({
    name: 'su_redo',
    description: 'Redo the last N undone SketchUp operations and report the real delta.',
    parameters: {
      count: { type: 'integer', description: 'How many steps to redo; defaults to 1.' },
      timeout_ms: { type: 'integer', description: 'Bridge timeout in milliseconds.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          action: { type: 'string', required: true },
          requested: { type: 'integer', required: true },
          result: { type: 'json', required: true },
        },
      },
      render: (_args, value) => renderJson(value),
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const client = makeClient(config)
      const count = Math.max(1, Math.min(20, Math.trunc(Number(args.count) || 1)))
      const result = await client.redo(count, { timeoutMs: args.timeout_ms ?? config.timeoutMs })
      return { action: 'redo', requested: count, result }
    },
  }))

  // 把桥/Ruby 的原始错误补一句"下一步怎么做"（1.46.0 的错误提示层）。
  return tools.map((tool) => {
    const execute = tool.execute
    if (typeof execute !== 'function') return tool
    return {
      ...tool,
      execute: async (...callArgs) => {
        try {
          return sanitizeJson(await execute.apply(tool, callArgs))
        } catch (error) {
          throw withHints(error)
        }
      },
    }
  })
}

export function apply(ctx, config) {
  assertConfig(config)
  registerSkills(ctx, config)
  for (const tool of createTools(config)) ctx.tools.register(tool)
}

export const internals = {
  createTools,
  ensureSession,
  extensionState,
  sessionWorkspace,
  resolveWorkspacePath,
  canonicalizeForGuard,
  isWithin,
  candidatePythonExecutables,
  pruneBackups,
  pruneAuditDir,
  errorHint,
  sanitizeJson,
  PIPELINE_ENTRYPOINTS,
  PACKAGE_ROOT,
  PACKAGE_VERSION,
  PIPELINE_ROOT,
}












