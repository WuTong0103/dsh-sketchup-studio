// ============================================================================
// dsh-sketchup-studio / lib/sketchup-extension.js
// Install the bundled SketchUp extension, locate SketchUp, launch/wait for it.
//
// 与 dsh-su 的版本相比，这里做了三件事：
//   1. SketchUp 版本不写死：扫描 %APPDATA%\SketchUp\SketchUp * 与常见安装
//      目录，取版本号最大的那个（本机是 SketchUp 2026）。
//   2. 配置文件同时写 port + workspace + shots —— 桥（Ruby 侧）读同一份文件，
//      所以两个进程永远指向同一个工作区和端口。
//   3. 数据目录改成 %LOCALAPPDATA%\dsh-su-studio，不和旧 dsh-su 抢配置。
// ============================================================================
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { cp, mkdir, readdir, readFile, rename, writeFile } from 'node:fs/promises'
import { createHash, randomBytes } from 'node:crypto'
import { join, relative, resolve } from 'node:path'
import { spawn, spawnSync } from 'node:child_process'

export const EXTENSION_DIR_NAME = 'dsh_su_studio'
export const LOADER_NAME = 'dsh_su_studio.rb'
export const DATA_DIR_NAME = 'dsh-su-studio'

function versionNumber(name) {
  const match = /(\d{2,4})/u.exec(name)
  return match ? Number(match[1]) : 0
}

/** SketchUp 的数据根：%APPDATA%\SketchUp（每个版本一个子目录）。 */
function sketchUpAppDataRoot() {
  const appData = process.env.APPDATA
  return appData ? join(appData, 'SketchUp') : null
}

/**
 * 所有已安装版本的 Plugins 目录，新的在前。
 * 例：%APPDATA%\SketchUp\SketchUp 2026\SketchUp\Plugins
 */
export function pluginsDirectories() {
  const root = sketchUpAppDataRoot()
  if (!root || !existsSync(root)) return []
  let entries = []
  try {
    entries = readdirSync(root, { withFileTypes: true })
  } catch {
    return []
  }
  return entries
    .filter((entry) => entry.isDirectory() && /^SketchUp\s+\d/u.test(entry.name))
    .map((entry) => entry.name)
    .sort((a, b) => versionNumber(b) - versionNumber(a))
    .map((name) => join(root, name, 'SketchUp', 'Plugins'))
    .filter((dir) => existsSync(dir))
}

/** 默认 Plugins 目录：本机已装的最新版本；都没有才退回惯例路径（兜底）。 */
export function defaultPluginsDirectory() {
  // 只认本机真实存在的版本目录；不再退回某个"惯例版本"的路径——
  // 猜错版本会把扩展装进一个永远不会被加载的目录。
  return pluginsDirectories()[0] ?? null
}

const SKETCHUP_ROOTS = () => {
  const programFiles = process.env.ProgramFiles || 'C:\\Program Files'
  const programFilesX86 = process.env['ProgramFiles(x86)'] || 'C:\\Program Files (x86)'
  const localAppData = process.env.LOCALAPPDATA || ''
  // Extra install roots can be supplied with SU_ROOT (semicolon-separated) for
  // non-default install locations; no machine-specific paths live in the source.
  const extraRoots = String(process.env.SU_ROOT || '')
    .split(';')
    .map((value) => value.trim())
    .filter(Boolean)
  const candidates = [
    ...extraRoots,
    join(programFiles, 'SketchUp'),
    join(programFilesX86, 'SketchUp'),
    localAppData ? join(localAppData, 'Programs', 'SketchUp') : null,
  ].filter((value) => typeof value === 'string' && value.trim() !== '')
  return candidates.filter((root) => existsSync(root))
}

function findExecutablesUnder(root) {
  const out = []
  const direct = join(root, 'SketchUp.exe')
  if (existsSync(direct)) out.push(direct)
  let entries = []
  try {
    entries = readdirSync(root, { withFileTypes: true })
  } catch {
    return out
  }
  for (const entry of entries) {
    if (!entry.isDirectory()) continue
    const nested = join(root, entry.name, 'SketchUp.exe')
    if (existsSync(nested)) out.push(nested)
    const nestedInner = join(root, entry.name, 'SketchUp', 'SketchUp.exe')
    if (existsSync(nestedInner)) out.push(nestedInner)
  }
  return out
}

/** Candidate SketchUp executables, newest version first (env override wins). */
export function candidateSketchUpExecutables() {
  const discovered = []
  for (const root of SKETCHUP_ROOTS()) discovered.push(...findExecutablesUnder(root))
  const sorted = discovered.sort((a, b) => versionNumber(b) - versionNumber(a))
  return [...new Set([process.env.SU_EXE, ...sorted].filter((value) => typeof value === 'string' && value.trim() !== ''))]
}

export function detectSketchUpExecutable() {
  return candidateSketchUpExecutables().find((candidate) => existsSync(candidate)) || null
}

function walkSkpFiles(root, depth, out) {
  if (depth < 0 || !existsSync(root)) return
  let entries
  try {
    entries = readdirSync(root, { withFileTypes: true })
  } catch {
    return
  }
  for (const entry of entries) {
    const fullPath = join(root, entry.name)
    if (entry.isDirectory()) walkSkpFiles(fullPath, depth - 1, out)
    else if (entry.isFile() && /\.skp$/iu.test(entry.name) && /templates?[\\/]/iu.test(fullPath)) out.push(fullPath)
  }
}

/**
 * 启动模板：SketchUp 在欢迎屏状态下不加载 Ruby 插件，所以启动时必须直接
 * 打开一个文档（这里用官方自带模板）。
 */
export function candidateTemplatePaths() {
  const candidates = [process.env.SU_TEMPLATE]
  const roots = []
  for (const executable of candidateSketchUpExecutables().slice(0, 6)) {
    roots.push(join(executable, '..', 'resources'))
    roots.push(join(executable, '..', '..', 'resources'))
  }
  const localeDirs = ['zh-cn', 'zh-CN', 'en-US', 'en-us', 'en']
  const names = ['Temp01a - Simple.skp', 'Temp01b - Simple.skp', 'Temp02a - Arch.skp', 'Temp02b - Arch.skp']
  for (const root of roots) {
    for (const locale of localeDirs) {
      for (const name of names) candidates.push(join(root, locale, 'Templates', name))
    }
    for (const name of names) candidates.push(join(root, 'Templates', name))
  }
  const filtered = candidates.filter((value) => typeof value === 'string' && value.trim() !== '')
  const direct = filtered.find((candidate) => existsSync(candidate))
  if (direct) return [direct]

  const discovered = []
  for (const root of roots) walkSkpFiles(root, 4, discovered)
  return [...new Set([...filtered, ...discovered])]
}

export function detectTemplatePath() {
  return candidateTemplatePaths().find((candidate) => existsSync(candidate)) || null
}

/** %LOCALAPPDATA%\dsh-su-studio (logs, config.json, tmp). */
export function bridgeDataDirectory() {
  const base = process.env.LOCALAPPDATA || process.env.TEMP || process.cwd()
  return join(base, DATA_DIR_NAME)
}

/** Content hash of a directory tree (sorted relative path + sha256 per file). */
async function hashTree(root) {
  const hash = createHash('sha256')
  const entries = []
  async function walk(dir) {
    const items = await readdir(dir, { withFileTypes: true })
    items.sort((a, b) => a.name.localeCompare(b.name))
    for (const item of items) {
      const full = join(dir, item.name)
      if (item.isDirectory()) {
        await walk(full)
        continue
      }
      const rel = relative(root, full).replace(/\\/gu, '/')
      entries.push([rel, createHash('sha256').update(await readFile(full)).digest('hex')])
    }
  }
  await walk(root)
  for (const [rel, digest] of entries) hash.update(`${rel}:${digest}\n`)
  return hash.digest('hex')
}

/**
 * 旧 dsh-su 扩展的 loader 会让 SketchUp 每次启动都多跑一个桥（47311）。
 * 合并版不需要它：把 loader 改名禁用（不删文件，随时可恢复）。
 */
export async function disableLegacyExtension(pluginsDirectory) {
  if (!pluginsDirectory) return { disabled: false, loader: null }
  const loader = join(pluginsDirectory, 'dsh_su_bridge.rb')
  if (!existsSync(loader)) return { disabled: false, loader }
  const target = `${loader}.disabled-by-studio`
  try {
    await rename(loader, target)
    return { disabled: true, loader: target }
  } catch (error) {
    return { disabled: false, loader, error: error instanceof Error ? error.message : String(error) }
  }
}

/**
 * Copy sketchup/ from the plugin package into SketchUp's Plugins folder.
 * Returns installed/previous versions and all paths involved.
 */
export async function ensureExtension(packageRoot, { pluginsDirectory, force = false, cleanupLegacy = true } = {}) {
  const detected = pluginsDirectory || defaultPluginsDirectory()
  if (!detected) throw new Error('cannot detect the SketchUp Plugins folder; set pluginsDirectory')
  const targetRoot = resolve(detected)

  const sourceDir = join(packageRoot, 'sketchup', EXTENSION_DIR_NAME)
  const sourceLoader = join(packageRoot, 'sketchup', LOADER_NAME)
  if (!existsSync(sourceDir) || !existsSync(sourceLoader)) {
    throw new Error(`bundled SketchUp extension missing under ${join(packageRoot, 'sketchup')}`)
  }

  const bundledVersion = (await readFile(join(sourceDir, 'VERSION'), 'utf8')).trim()
  const targetDir = join(targetRoot, EXTENSION_DIR_NAME)
  const targetLoader = join(targetRoot, LOADER_NAME)
  const targetVersionFile = join(targetDir, 'VERSION')

  let previousVersion = null
  if (existsSync(targetVersionFile)) previousVersion = (await readFile(targetVersionFile, 'utf8')).trim()

  // 只看 VERSION 会漏掉"改了代码但忘了 bump"（开发期踩过）；
  // 这里同时比 loader 内容与整棵扩展目录的内容哈希。
  const sourceHash = await hashTree(sourceDir)
  const targetHash = existsSync(targetDir) ? await hashTree(targetDir) : null
  const loaderSame = existsSync(targetLoader) &&
    (await readFile(targetLoader, 'utf8')) === (await readFile(sourceLoader, 'utf8'))
  const contentChanged = previousVersion === bundledVersion && targetHash !== null && sourceHash !== targetHash
  const needsInstall = force || previousVersion !== bundledVersion || !loaderSame || sourceHash !== targetHash

  if (needsInstall) {
    await mkdir(targetRoot, { recursive: true })
    await cp(sourceDir, targetDir, { recursive: true, force: true })
    await cp(sourceLoader, targetLoader, { force: true })
  }

  const legacy = cleanupLegacy ? await disableLegacyExtension(targetRoot) : { disabled: false, loader: null }
  return {
    pluginsDirectory: targetRoot,
    extensionDirectory: targetDir,
    loaderPath: targetLoader,
    version: bundledVersion,
    previousVersion,
    installed: needsInstall,
    contentHash: sourceHash,
    contentChanged,
    legacy,
  }
}

/**
 * Write %LOCALAPPDATA%\dsh-su-studio\config.json.
 * Ruby 侧（ops.rb 的 Paths）读的也是这份 —— 一个真源，两边不吵架。
 */
export async function writeBridgeConfig({ port, host = '', workspace, shots, dataDirectory = bridgeDataDirectory(), rotateToken = false }) {
  await mkdir(dataDirectory, { recursive: true })
  const configPath = join(dataDirectory, 'config.json')
  let previous = {}
  try {
    previous = JSON.parse(await readFile(configPath, 'utf8'))
  } catch {
    previous = {}
  }
  const config = {
    ...previous,
    // Persistent random secret shared by Node, Python and the Ruby bridge.
    // Preserve it across workspace/port updates so running SketchUp sessions
    // do not become unreachable after every su_ensure call. rotateToken forces
    // a fresh secret (the running SketchUp must be restarted to pick it up).
    token: rotateToken
      ? randomBytes(32).toString('hex')
      : (typeof previous.token === 'string' && previous.token.length >= 32)
        ? previous.token
        : randomBytes(32).toString('hex'),
    port,
    ...(host ? { host } : {}),
    ...(workspace ? { workspace } : {}),
    ...(shots ? { shots } : {}),
    updatedAt: new Date().toISOString(),
  }
  await writeFile(configPath, JSON.stringify(config, null, 2), 'utf8')
  return configPath
}

export function readBridgeConfig(dataDirectory = bridgeDataDirectory()) {
  try {
    return JSON.parse(readFileSync(join(dataDirectory, 'config.json'), 'utf8'))
  } catch {
    return null
  }
}

/** True when at least one SketchUp.exe process is running (best effort). */
export function sketchupProcesses() {
  if (process.platform !== 'win32') return []
  const result = spawnSync('tasklist', ['/FI', 'IMAGENAME eq SketchUp.exe', '/FO', 'CSV', '/NH'], {
    encoding: 'utf8',
    windowsHide: true,
    timeout: 15000,
  })
  if (result.status !== 0 || typeof result.stdout !== 'string') return []
  return result.stdout
    .split(/\r?\n/u)
    .map((line) => line.trim())
    .filter((line) => line.startsWith('"SketchUp.exe"'))
    .map((line) => line.split('","').map((cell) => cell.replace(/^"|"$/gu, '')))
    .map((cells) => ({ image: cells[0], pid: Number(cells[1]), session: cells[2] }))
    .filter((entry) => Number.isFinite(entry.pid))
}

/** Launch SketchUp directly into a model so plugins load (skips the welcome screen). */
export function launchSketchUp({ executable, templatePath, extraArgs = [] }) {
  if (!executable) throw new Error('sketchupExecutable is not configured')
  const args = []
  if (templatePath) {
    if (!existsSync(templatePath)) throw new Error(`SketchUp template not found: ${templatePath}`)
    args.push(templatePath)
  }
  args.push(...extraArgs)
  const child = spawn(executable, args, {
    detached: true,
    stdio: 'ignore',
    windowsHide: false,
  })
  child.unref()
  return { pid: child.pid, executable, templatePath: templatePath || null }
}

/** Poll the bridge until it answers or the deadline passes. */
export async function waitForBridge(client, { launchTimeoutMs = 240000, intervalMs = 1500, signal } = {}) {
  const deadline = Date.now() + launchTimeoutMs
  const debug = process.env.SU_DEBUG === '1'
  let lastError = null
  let attempts = 0
  while (Date.now() < deadline) {
    if (signal?.aborted) throw new Error('cancelled')
    attempts += 1
    try {
      const ping = await client.ping(2500)
      if (ping) {
        if (debug) console.error(`[dsh-studio] bridge answered after ${attempts} attempt(s): ${JSON.stringify(ping)}`)
        return ping
      }
      lastError = null
    } catch (error) {
      lastError = error
      if (debug) console.error(`[dsh-studio] bridge poll ${attempts} failed: ${error.message}`)
    }
    await new Promise((resolvePromise) => setTimeout(resolvePromise, intervalMs))
  }
  throw new Error(
    `SketchUp bridge did not appear within ${Math.round(launchTimeoutMs / 1000)}s` +
      (lastError ? ` (${lastError instanceof Error ? lastError.message : String(lastError)})` : ''),
  )
}

/** Wait until the bridge port stops answering (used by stop). */
export async function waitForBridgeClosed(client, { waitMs = 25000, intervalMs = 750 } = {}) {
  const deadline = Date.now() + waitMs
  while (Date.now() < deadline) {
    if (!(await client.alive(1500))) return true
    await new Promise((resolvePromise) => setTimeout(resolvePromise, intervalMs))
  }
  return !(await client.alive(1500))
}


