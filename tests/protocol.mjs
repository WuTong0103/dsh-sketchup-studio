// Protocol test: drive lib/su-bridge.js against a fake in-process TCP bridge.
// No SketchUp, no DSH runtime — proves the request envelope, error mapping,
// timeouts and every typed wrapper the tools use.
import assert from 'node:assert/strict'
import net from 'node:net'
import { SuBridgeClient, SuBridgeError } from '../lib/su-bridge.js'

const requests = []
let behaviour = (request) => ({ id: request.id, ok: true, result: {} })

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
      requests.push(request)
      const reply = behaviour(request)
      if (reply) socket.write(`${JSON.stringify(reply)}\n`)
    }
  })
})

await new Promise((resolve, reject) => {
  server.once('error', reject)
  server.listen(0, '127.0.0.1', resolve)
})
const port = server.address().port
const bridgeToken = 'a'.repeat(64)
const client = new SuBridgeClient({ port, timeoutMs: 4000, token: bridgeToken })

try {
  // ---- success path ---------------------------------------------------------
  behaviour = (request) => ({ id: request.id, ok: true, result: { pong: true, echo: request.cmd } })
  assert.deepEqual(await client.ping(2000), { pong: true, echo: 'ping' })
  assert.equal(requests.at(-1).cmd, 'ping')
  assert.equal(requests.at(-1).token, bridgeToken)
  assert.ok(typeof requests.at(-1).id === 'string' && requests.at(-1).id.length > 0)
  assert.equal(await client.alive(2000), true)

  // ---- typed wrappers send the documented params ---------------------------
  behaviour = (request) => ({ id: request.id, ok: true, result: request })
  const run = await client.run('C:/w/task.rb', { a: '1' })
  assert.equal(run.script, 'C:/w/task.rb')
  assert.deepEqual(run.args, { a: '1' })

  const evalResult = await client.eval('1 + 1', { preview: true, opName: 'dry' })
  assert.deepEqual(evalResult.code, '1 + 1')
  assert.equal(evalResult.preview, true)
  assert.equal(evalResult.op_name, 'dry')

  const capture = await client.capture('C:/w/a.png', { width: 800, height: 600, zoom: false })
  assert.equal(capture.cmd, 'capture')
  assert.equal(capture.zoom, false)

  const undo = await client.undo(2)
  assert.equal(undo.count, 2)

  const measure = await client.measure([0, 0, 0], [1000, 0, 0])
  assert.deepEqual(measure.from, [0, 0, 0])
  assert.deepEqual(measure.to, [1000, 0, 0])

  const eraseAll = await client.erase({ all: true, confirm: true })
  assert.equal(eraseAll.all, true)
  assert.equal(eraseAll.confirm, true)

  const eraseIds = await client.erase({ ids: [12, 13] })
  assert.deepEqual(eraseIds.ids, [12, 13])

  const focus = await client.focus([7])
  assert.deepEqual(focus.ids, [7])

  const exportResult = await client.exportFile('C:/w/m.dae')
  assert.equal(exportResult.allow_outside, false)

  const info = await client.call('info', { scope: 'all', limit: 5 })
  assert.equal(info.result.scope, 'all')

  // ---- error mapping --------------------------------------------------------
  behaviour = (request) => ({ id: request.id, ok: false, error: 'boom: bad args' })
  await assert.rejects(() => client.eval('x'), (error) => {
    assert.ok(error instanceof SuBridgeError)
    assert.match(error.message, /boom/)
    return true
  })

  // ---- timeout --------------------------------------------------------------
  behaviour = () => null
  await assert.rejects(() => client.call('ping', {}, { timeoutMs: 300 }), /timeout/i)

  // ---- unreachable port -----------------------------------------------------
  const dead = new SuBridgeClient({ port: 1, timeoutMs: 500 })
  assert.equal(await dead.ping(300), null)

  console.log(JSON.stringify({
    ok: true,
    requests: requests.length,
    commands: [...new Set(requests.map((request) => request.cmd))].sort(),
  }, null, 2))
} finally {
  await new Promise((resolve) => server.close(resolve))
}



