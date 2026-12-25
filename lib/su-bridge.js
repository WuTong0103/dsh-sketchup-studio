// ============================================================================
// dsh-sketchup-studio / lib/su-bridge.js
// Pure-Node client for the in-SketchUp DSH Studio bridge (TCP, JSON lines).
//
// 协议是两种信封共存的（见 sketchup/dsh_su_studio/server.rb）：
//   · 本文件用 cmd 信封 —— DSH 工具层
//   · pipeline/sk_client.py 用 action 信封 —— 图纸建模工具链
// 两条路都打到同一个端口、同一个 SketchUp 扩展。
// ============================================================================
import net from 'node:net'
import { randomUUID } from 'node:crypto'

export class SuBridgeError extends Error {
  constructor(message, { response = null, code = null, cause = undefined } = {}) {
    super(message)
    this.name = 'SuBridgeError'
    this.response = response
    this.code = code
    if (cause) this.cause = cause
  }
}

/** One request/response round-trip against the bridge. */
export class SuBridgeClient {
  constructor({ host = '127.0.0.1', port = 47321, timeoutMs = 180000, token = null } = {}) {
    this.host = host
    this.port = port
    this.timeoutMs = timeoutMs
    this.token = typeof token === 'string' && token.length >= 32 ? token : null
  }

  get endpoint() {
    return `${this.host}:${this.port}`
  }

  call(cmd, params = {}, { timeoutMs } = {}) {
    const request = { id: randomUUID().slice(0, 8), cmd, ...params }
    if (this.token) request.token = this.token
    const payload = Buffer.from(JSON.stringify(request) + '\n', 'utf8')
    const timeout = Math.min(Math.max(1000, Number(timeoutMs) || this.timeoutMs), 2_147_000_000)

    return new Promise((resolve, reject) => {
      const socket = net.createConnection({ host: this.host, port: this.port })
      let settled = false
      let buffer = ''

      const finish = (error, value) => {
        if (settled) return
        settled = true
        socket.removeAllListeners()
        socket.destroy()
        if (error) reject(error)
        else resolve(value)
      }

      socket.setTimeout(timeout)
      socket.once('connect', () => {
        socket.write(payload)
      })
      socket.on('data', (chunk) => {
        buffer += chunk.toString('utf8')
        const newline = buffer.indexOf('\n')
        if (newline < 0) return
        const line = buffer.slice(0, newline)
        let response
        try {
          response = JSON.parse(line)
        } catch (error) {
          finish(new SuBridgeError(`invalid JSON from bridge: ${line.slice(0, 200)}`, { cause: error }))
          return
        }
        if (response && response.ok) finish(null, response)
        else {
          const detail = typeof response?.error === 'string' ? response.error : JSON.stringify(response?.error ?? 'bridge command failed')
          finish(new SuBridgeError(detail, { response, code: response?.code ?? null }))
        }
      })
      socket.on('timeout', () => {
        finish(new SuBridgeError(`bridge timeout after ${timeout} ms (cmd=${cmd})`))
      })
      socket.on('error', (error) => {
        finish(new SuBridgeError(`cannot reach SketchUp bridge at ${this.endpoint}: ${error.message}`, { cause: error }))
      })
      socket.on('close', () => {
        if (!settled) finish(new SuBridgeError(`bridge closed before replying (cmd=${cmd})`))
      })
    })
  }

  /** Returns the ping payload, or null when the bridge is not reachable. */
  async ping(timeoutMs = 3000) {
    try {
      const response = await this.call('ping', {}, { timeoutMs })
      return response.result ?? {}
    } catch {
      return null
    }
  }

  async alive(timeoutMs = 3000) {
    return (await this.ping(timeoutMs)) !== null
  }

  async info(timeoutMs = 30000) {
    const response = await this.call('info', {}, { timeoutMs })
    return response.result ?? {}
  }

  async setup({ lengthUnit = 4 } = {}, timeoutMs = 30000) {
    const response = await this.call('setup', { length_unit: lengthUnit }, { timeoutMs })
    return response.result ?? {}
  }

  async run(script, args = {}, { timeoutMs, undo, preview, backup } = {}) {
    const params = { script, args }
    if (typeof undo === 'boolean') params.undo = undo
    if (preview === true) params.preview = true
    if (typeof backup === 'boolean') params.backup = backup
    const response = await this.call('run', params, { timeoutMs })
    return response.result ?? {}
  }

  /**
   * Camera get/set/front/save/restore (extension 1.46+).
   * `params` uses the cmd envelope with a `mode` key — the bridge rejects any
   * request that carries a top-level `action` (legacy envelope, removed in 1.3.0):
   * { mode, eye, target, up, fov, perspective, name }.
   */
  async camera(params = {}, { timeoutMs } = {}) {
    const response = await this.call('camera', params, { timeoutMs })
    return response.result ?? {}
  }

  /**
   * Texture UV inspect/apply (extension 1.46+).
   * `params`: { mode, group, ids, material, u_axis, v_axis, rotation_deg, flip_u, flip_v, max }.
   */
  async texture(params = {}, { timeoutMs } = {}) {
    const response = await this.call('texture', params, { timeoutMs })
    return response.result ?? {}
  }

  async eval(code, { timeoutMs, preview = false, opName = null, print = false } = {}) {
    const params = { code }
    if (preview) params.preview = true
    if (opName) params.op_name = opName
    if (print) params.print = true
    const response = await this.call('eval', params, { timeoutMs })
    return response.result ?? {}
  }

  async save(path, { overwrite = false, timeoutMs } = {}) {
    const response = await this.call('save', { path, overwrite }, { timeoutMs })
    return response.result ?? {}
  }

  async capture(path, { width = 1600, height = 1100, zoom = true, renderMode = null, timeoutMs } = {}) {
    const params = { path, width, height, zoom }
    if (Number.isInteger(renderMode)) params.render_mode = renderMode
    const response = await this.call('capture', params, { timeoutMs })
    return response.result ?? {}
  }

  async history(limit = 25, { timeoutMs } = {}) {
    const response = await this.call('history', { limit }, { timeoutMs })
    return response.result ?? {}
  }

  async undo(count = 1, { timeoutMs } = {}) {
    const response = await this.call('undo', { count }, { timeoutMs })
    return response.result ?? {}
  }

  async redo(count = 1, { timeoutMs } = {}) {
    const response = await this.call('redo', { count }, { timeoutMs })
    return response.result ?? {}
  }

  async measure(from, to, { timeoutMs } = {}) {
    const response = await this.call('measure', { from, to }, { timeoutMs })
    return response.result ?? {}
  }

  async focus(ids = null, { timeoutMs } = {}) {
    const params = ids && ids.length > 0 ? { ids } : {}
    const response = await this.call('focus', params, { timeoutMs })
    return response.result ?? {}
  }

  async select(ids, { timeoutMs } = {}) {
    const response = await this.call('select', { ids: Array.isArray(ids) ? ids : [ids] }, { timeoutMs })
    return response.result ?? {}
  }

  async erase({ ids = null, all = false, confirm = false } = {}, { timeoutMs } = {}) {
    const params = all ? { all: true, confirm } : { ids: Array.isArray(ids) ? ids : [ids] }
    const response = await this.call('erase', params, { timeoutMs })
    return response.result ?? {}
  }

  async importFile(path, { timeoutMs } = {}) {
    const response = await this.call('import', { path }, { timeoutMs })
    return response.result ?? {}
  }

  async exportFile(path, { allowOutside = false, timeoutMs } = {}) {
    const response = await this.call('export', { path, allow_outside: allowOutside }, { timeoutMs })
    return response.result ?? {}
  }

  async quit(timeoutMs = 10000) {
    try {
      const response = await this.call('quit', {}, { timeoutMs })
      return response.result ?? { quitting: true }
    } catch (error) {
      return { quitting: false, error: error instanceof Error ? error.message : String(error) }
    }
  }
}
