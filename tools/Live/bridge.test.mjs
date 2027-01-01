// 用假的 Streamer.bot 與假的 NekoLive 跑完整流程，寫進暫存資料夾，不碰遊戲。node --test tools/Live
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync} from 'node:fs'
import {createServer} from 'node:http'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {test} from 'node:test'
import {setTimeout as wait} from 'node:timers/promises'
import {Bridge, checkTable, clean, fromNeko, fromTwitch, fromYouTube, listen, poll, readKeys} from './bridge.mjs'

const Table = JSON.parse(readFileSync(new URL('./對應表.json', import.meta.url), 'utf8'))
const redeem = (id, title, at = Date.now()) => ({id, user_name: '小明', user_input: '../../車輛.txt', reward: {title, cost: 500}, redeemed_at: new Date(at).toISOString()})
const superchat = (id, micros, currency = 'TWD', at = Date.now()) => ({eventId: id, microAmount: micros, currencyCode: currency, user: {name: '阿花'}, message: '汽車', publishedAt: new Date(at).toISOString()})
const order = (id, amount, at = Date.now()) => ({order_id: id, amount, currency: 'TWD', nickname: '路過的貓', message: 'hi', paid_at: new Date(at).toISOString(), created_at: new Date(at).toISOString()})

function setup(t, change = {}) {
  const folder = mkdtempSync(join(tmpdir(), 'live-'))
  t.after(() => rmSync(folder, {recursive: true, force: true}))
  mkdirSync(join(folder, '更新'))
  writeFileSync(join(folder, '對應表.json'), JSON.stringify({...Table, 更新資料夾: '更新', ...change}))
  const clock = {at: Date.now()}
  const make = () => new Bridge(folder, {now: () => clock.at, print() {}})
  return {folder, clock, make, bridge: make(), read: name => readFileSync(join(folder, '更新', name), 'utf8'),
    log: () => readdirSync(join(folder, '紀錄')).filter(n => n.endsWith('.txt')).map(n => readFileSync(join(folder, '紀錄', n), 'utf8')).join('')}
}

async function until(what, limit = 5000) {
  for (const end = Date.now() + limit; Date.now() < end; await wait(10)) if (what()) return
  assert.fail('等不到：' + what)
}

test('暱稱只留安全的文字', () => {
  assert.equal(clean('小明'), '小明')
  assert.equal(clean('a\u202Eb\nc'), 'a b c')
  assert.equal(clean('來看 https://x.y'), '一位觀眾')
  assert.equal(clean('壞 .字', ['壞字']), '一位觀眾')
  assert.equal(clean(''), '一位觀眾')
  assert.equal([...clean('長'.repeat(50))].length, 21)
  assert(!/[<>%{}]/.test(clean('<b>%user%{x}')))
})

test('對應表寫錯會擋下來', () => {
  checkTable(Table)
  const bad = change => assert.throws(() => checkTable({...Table, ...change}))
  bad({事件: {...Table.事件, 壞: {檔案: '../x.txt', 內容: '1', 冷卻秒: 1}}})
  bad({事件: {...Table.事件, 壞: {檔案: 'x.exe', 內容: '1', 冷卻秒: 1}}})
  bad({對應: [{來源: 'twitch', 獎勵名稱: 'x', 事件: '沒有'}]})
  bad({對應: [{來源: '斗內', 事件: '換車'}]})
})

test('金額選最高的一級，關掉的事件往下一級，外幣換算', t => {
  const {bridge} = setup(t)
  const pick = (amount, currency) => bridge.match({source: 'youtube', amount, currency})
  assert.equal(pick(74, 'TWD'), undefined)
  assert.equal(pick(75, 'TWD'), '換車')
  assert.equal(pick(5000, 'TWD'), '變黃昏')  // 下雨、摔車與對撞還沒開
  assert.equal(pick(3, 'USD'), '換車')
  assert.equal(pick(100, 'XYZ'), undefined)
  bridge.table.事件.對撞.啟用 = true
  assert.equal(pick(5000, 'TWD'), '對撞')
  assert.equal(fromYouTube({foo: 1}), null)
  assert.equal(fromTwitch({}), null)
  assert.equal(fromNeko({order_id: 'x', amount: 0}), null)
  assert.equal(fromNeko({...order('x', 5), is_anonymous: true}).who, '匿名')
})

test('排隊、冷卻、不重複、輪流換車', t => {
  const {bridge, clock, read, make} = setup(t)
  bridge.receive(fromTwitch(redeem('1', '換車')))
  bridge.receive(fromTwitch(redeem('1', '換車')))
  bridge.receive(fromTwitch(redeem('2', '換車')))
  bridge.receive(fromTwitch(redeem('3', '變黃昏')))
  assert.equal(bridge.queue.length, 3)
  bridge.step()
  assert.equal(read('車輛.txt'), '汽車')
  bridge.step()
  assert.equal(bridge.queue.length, 2)  // 事件之間至少隔 10 秒
  clock.at += 10_000
  bridge.step()  // 換車還在冷卻，先做變黃昏
  assert.equal(read('天色.txt'), '-1 60')
  const again = make()  // 重開後排隊、冷卻與已處理的編號都還在
  again.receive(fromTwitch(redeem('2', '換車')))
  assert.equal(again.queue.length, 1)
  clock.at += 20_000
  again.step()
  assert.equal(read('車輛.txt'), '汽車')
  clock.at += 30_000
  again.step()
  assert.equal(read('車輛.txt'), '機車')
  assert.equal(again.queue.length, 0)
})

test('坐汽車時先換回機車，再觸發摔車', t => {
  const {bridge, clock, folder, read, log} = setup(t)
  bridge.table.事件.摔車.啟用 = true
  writeFileSync(join(folder, '更新', '車輛.txt'), '汽車')
  bridge.receive(fromNeko(order('1', 500)))
  bridge.step()
  assert.equal(read('車輛.txt'), '機車')
  assert(!existsSync(join(folder, '更新', '車禍.txt')))
  clock.at += 9_000
  bridge.step()
  assert.equal(bridge.queue.length, 1)
  clock.at += 1_000
  bridge.step()
  assert.equal(read('車禍.txt'), '摔車')
  assert.equal(bridge.queue.length, 0)
  assert(log().includes('要先換成機車'))
})

test('車禍佔用 70 秒，被略過會重試，三次都沒演就記下來', t => {
  const {bridge, clock, folder, read, log} = setup(t)
  bridge.table.事件.摔車.啟用 = true
  const report = text => writeFileSync(join(folder, '更新', '車禍結果.txt'), text)
  bridge.receive(fromNeko(order('1', 500)))
  bridge.receive(fromTwitch(redeem('2', '換車')))
  bridge.step()
  report('略過 上一次還沒演完')
  bridge.step()
  assert.deepEqual(bridge.queue.map(one => one.name), ['摔車', '換車'])
  clock.at += 10_000
  writeFileSync(join(folder, '更新', '車禍.txt'), '')
  bridge.step()
  assert.equal(read('車禍.txt'), '摔車')
  assert(!existsSync(join(folder, '更新', '車禍結果.txt')))
  report('演出 摔車')
  clock.at += 60_000
  bridge.step()
  assert(log().includes('已演出「摔車」'))
  assert(!existsSync(join(folder, '更新', '車輛.txt')))  // 演出中不換車
  clock.at += 10_000
  bridge.step()
  assert.equal(read('車輛.txt'), '汽車')

  writeFileSync(join(folder, '更新', '車輛.txt'), '機車')
  clock.at += 600_000
  bridge.receive(fromNeko(order('3', 500, clock.at)))
  for (let k = 0; k < 400; k += 5, clock.at += 5000) bridge.step()
  assert.equal(log().split('觸發「摔車」').length - 1, 5)
  assert(log().includes('試了 3 次，沒有演出（遊戲沒有讀到）') && log().includes('編號 斗內:3'))
  assert.equal(bridge.queue.length, 0)
})

test('遊戲讀到後晚回報不重演，重試沒用的原因直接記下來', t => {
  const {bridge, clock, folder, read, log} = setup(t)
  bridge.table.事件.摔車.啟用 = true
  const put = (name, text) => writeFileSync(join(folder, '更新', name), text)
  const run = seconds => { for (let k = 0; k < seconds; k += 5, clock.at += 5000) bridge.step() }
  const times = () => log().split('觸發「摔車」').length - 1
  bridge.receive(fromNeko(order('1', 500)))
  bridge.receive(fromTwitch(redeem('2', '換車')))
  run(1)
  put('車禍.txt', '')
  run(200)
  assert.equal(times(), 1)
  assert(!existsSync(join(folder, '更新', '車輛.txt')))  // 還可能會演，先不換車
  put('車禍結果.txt', '演出 摔車')
  run(2)
  assert(log().includes('已演出「摔車」'))
  assert.equal(read('車輛.txt'), '汽車')
  put('車輛.txt', '機車')
  clock.at += 600_000
  bridge.receive(fromNeko(order('3', 500, clock.at)))
  run(1)
  put('車禍結果.txt', '略過 沒有騎士模型')
  run(100)
  assert.equal(times(), 2)
  clock.at += 600_000
  bridge.receive(fromNeko(order('4', 500, clock.at)))
  run(1)
  put('車禍.txt', '')
  run(400)
  assert.equal(times(), 3)
  for (const id of ['3', '4']) assert(log().includes('編號 斗內:' + id))
})

test('時間到恢復原樣，連續觸發記得最早的，手動改過就不動', t => {
  const {bridge, clock, folder, read, make} = setup(t)
  const put = text => writeFileSync(join(folder, '更新', '天色.txt'), text)
  put('9 60')
  bridge.receive(fromTwitch(redeem('1', '變清晨')))
  bridge.receive(fromTwitch(redeem('2', '變黃昏')))
  bridge.step()
  assert.equal(read('天色.txt'), 'dawn 60')
  clock.at += 10_000
  bridge.step()
  assert.equal(read('天色.txt'), '-1 60')
  const again = make()
  again.stop(true)
  clock.at += 599_000
  again.step()
  assert.equal(read('天色.txt'), '-1 60')
  clock.at += 1_000
  again.step()
  assert.equal(read('天色.txt'), '9 60')
  again.stop(false)
  again.receive(fromTwitch(redeem('3', '變清晨', clock.at)))
  again.step()
  put('5 60')
  clock.at += 700_000
  again.step()
  assert.equal(read('天色.txt'), '5 60')
  again.table.事件.下雨.啟用 = true
  again.receive(fromNeko(order('4', 300, clock.at)))
  again.step()
  assert.equal(read('天氣.txt'), '雨 30')
  clock.at += 600_000
  again.step()
  assert.equal(read('天氣.txt'), '自動 30')
})

test('換路線排定後等進入，不重觸發', t => {
  const {bridge, clock, folder, read, log} = setup(t)
  bridge.table.事件.去看紅綠燈.啟用 = true
  bridge.table.對應.push({來源: 'twitch', 獎勵名稱: '去看紅綠燈', 事件: '去看紅綠燈'})
  const report = text => writeFileSync(join(folder, '更新', '路線結果.txt'), text)
  const run = seconds => { for (let k = 0; k < seconds; k += 5, clock.at += 5000) bridge.step() }
  bridge.receive(fromTwitch(redeem('1', '去看紅綠燈')))
  run(1)
  assert.equal(read('路線.txt'), '紅綠燈 一次 馬上')
  report('排定 紅綠燈 1234')
  run(100)
  assert(bridge.waiting)
  report('進入 紅綠燈')
  run(1)
  assert(!bridge.waiting && log().includes('遊戲回報已進入「去看紅綠燈」'))
  clock.at += 600_000
  bridge.receive(fromTwitch(redeem('2', '去看紅綠燈', clock.at)))
  run(1)
  report('排定 紅綠燈 1234')
  run(400)
  assert.equal(log().split('觸發「去看紅綠燈」').length - 1, 2)
  assert(log().includes('編號 twitch:2'))
  const times = () => log().split('觸發「去看紅綠燈」').length - 1
  clock.at += 600_000
  bridge.receive(fromTwitch(redeem('3', '去看紅綠燈', clock.at)))
  run(5)
  report('略過 已經排定，馬上就去')
  run(5)
  assert(bridge.waiting)  // 等前一位的「進入」
  report('略過 岔路口的地圖載不出來')
  run(5)
  bridge.receive(fromTwitch(redeem('4', '換車', clock.at)))
  run(100)
  assert.equal(times(), 3)
  assert.equal(read('車輛.txt'), '汽車')  // 等重試時別的事件照常
  run(100)
  assert.equal(times(), 4)
  report('略過 正在走這條路線')
  run(140)
  assert.equal(times(), 4)
  run(20)
  assert.equal(times(), 5)
  report('略過 沒有這條路線')
  run(300)
  assert.equal(times(), 5)
  assert(log().includes('編號 twitch:3'))
})

test('全部停用、太久以前、排隊已滿都不觸發並留下紀錄', t => {
  const {bridge, clock, folder, log} = setup(t, {最多排隊: 2})
  bridge.receive(fromNeko(order('old', 100, clock.at - 11 * 60_000)))
  assert.equal(bridge.queue.length, 0)
  for (const id of ['a', 'b', 'c']) bridge.receive(fromNeko(order(id, 100)))
  assert.equal(bridge.queue.length, 2)
  bridge.stop(true)
  bridge.step()
  bridge.receive(fromNeko(order('d', 100)))
  assert.equal(bridge.queue.length, 0)
  assert(!existsSync(join(folder, '更新', '車輛.txt')))
  bridge.stop(false)
  bridge.receive(fromNeko(order('e', 100)))
  bridge.step()
  assert(existsSync(join(folder, '更新', '車輛.txt')))
  for (const word of ['太久以前', '排隊已滿', '清掉排隊中的 2 個', '已全部停用，沒有觸發', '觸發「換車」']) assert(log().includes(word), word)
})

test('對應表改了馬上生效，改壞了沿用上一份，找不到遊戲時先排著', t => {
  const {bridge, folder, log, read} = setup(t)
  writeFileSync(join(folder, '對應表.json'), '{壞掉')
  bridge.step()
  bridge.receive(fromTwitch(redeem('1', '換車')))
  rmSync(join(folder, '更新'), {recursive: true})
  bridge.step()
  assert.equal(bridge.queue.length, 1)
  mkdirSync(join(folder, '更新'))
  bridge.step()
  assert.equal(read('車輛.txt'), '汽車')
  writeFileSync(join(folder, '對應表.json'), JSON.stringify({...Table, 更新資料夾: '更新', 最多排隊: 7}))
  bridge.step()
  assert.equal(bridge.table.最多排隊, 7)
  assert(log().includes('先繼續用上一份'))
})

test('金鑰檔', t => {
  const {folder} = setup(t)
  writeFileSync(join(folder, 'k.txt'), '\uFEFF# 說明=1\r\nNEKOLIVE_KEY= nk_a=b \r\n')
  assert.deepEqual(readKeys(join(folder, 'k.txt')), {NEKOLIVE_KEY: 'nk_a=b'})
})

/** 只夠測試用的 WebSocket 伺服器，照 Streamer.bot 的文件回應。 */
function fakeBot(port, password) {
  const hash = text => createHash('sha256').update(text).digest('base64')
  const sockets = new Set(), got = []
  const send = (socket, body) => {
    const data = Buffer.from(JSON.stringify(body))
    socket.write(Buffer.concat([data.length < 126 ? Buffer.from([0x81, data.length]) : Buffer.from([0x81, 126, data.length >> 8, data.length & 255]), data]))
  }
  const server = createServer().on('upgrade', (request, socket) => {
    const accept = createHash('sha1').update(request.headers['sec-websocket-key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64')
    socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`)
    sockets.add(socket)
    socket.on('error', () => {}).on('close', () => sockets.delete(socket))
    send(socket, {request: 'Hello', info: {}, authentication: {salt: 'salt', challenge: 'dare'}})
    let rest = Buffer.alloc(0)
    socket.on('data', chunk => {
      rest = Buffer.concat([rest, chunk])
      while (rest.length > 6) {
        const short = rest[1] & 127, head = short === 126 ? 4 : 2, size = short === 126 ? rest.readUInt16BE(2) : short
        if (rest.length < head + 4 + size) return
        const mask = rest.subarray(head, head + 4), body = Buffer.from(rest.subarray(head + 4, head + 4 + size).map((b, k) => b ^ mask[k % 4]))
        const code = rest[0] & 15
        rest = rest.subarray(head + 4 + size)
        if (code !== 1) return socket.end()
        const ask = JSON.parse(body)
        got.push(ask)
        const ok = ask.request !== 'Authenticate' || ask.authentication === hash(hash(password + 'salt') + 'dare')
        send(socket, {id: ask.id, status: ok ? 'ok' : 'error'})
      }
    })
  })
  return new Promise(done => server.listen(port, '127.0.0.1', () => done({port: server.address().port, got,
    emit: (source, type, data) => sockets.forEach(socket => send(socket, {event: {source, type}, data})),
    close: () => { sockets.forEach(socket => socket.destroy()); return new Promise(end => server.close(end)) }})))
}

test('假的 Streamer.bot：登入、收事件、斷線後重連', async t => {
  const {bridge, log} = setup(t)
  const stop = new AbortController()
  let bot = await fakeBot(0, '密碼')
  const running = listen(bridge, `ws://127.0.0.1:${bot.port}/`, '密碼', stop.signal, 50)
  t.after(async () => { stop.abort(); await bot.close(); await running })
  await until(() => bot.got.some(ask => ask.request === 'Subscribe'))
  bot.emit('Twitch', 'RewardRedemption', redeem('t1', '換車'))
  bot.emit('YouTube', 'SuperChat', superchat('y1', 150_000_000))
  bot.emit('YouTube', 'SuperChat', {odd: 1})
  await until(() => bridge.queue.length === 2 && log().includes('看不懂的 YouTube SuperChat，欄位：odd'))
  await bot.close()
  await until(() => log().includes('沒有連上 Streamer.bot'))
  bot = await fakeBot(bot.port, '密碼')
  await until(() => bot.got.some(ask => ask.request === 'Subscribe'))
  bot.emit('Twitch', 'RewardRedemption', redeem('t1', '換車'))
  bot.emit('Twitch', 'RewardRedemption', redeem('t2', '變清晨'))
  await until(() => bridge.queue.length === 3)
  assert.deepEqual(bridge.queue.map(one => one.name), ['換車', '變黃昏', '變清晨'])
})

test('假的 NekoLive：分頁、出錯後重試、金鑰不寫進紀錄', async t => {
  const {bridge, log} = setup(t)
  const stop = new AbortController()
  let asks = 0
  const seen = []
  const server = createServer((request, reply) => {
    seen.push(request)
    const url = new URL(request.url, 'http://x'), next = url.searchParams.get('cursor')
    reply.setHeader('content-type', 'application/json')
    if (++asks === 3) { reply.statusCode = 429; reply.setHeader('retry-after', '0.05'); return reply.end('{}') }
    reply.end(JSON.stringify({success: true, data: {orders: [next ? order('n1', 150) : order('n2', 75)],
      pagination: next ? {has_more: false, next_cursor: null} : {has_more: true, next_cursor: 'p2'}}}))
  })
  await new Promise(done => server.listen(0, '127.0.0.1', done))
  const running = poll(bridge, `http://127.0.0.1:${server.address().port}`, 'nk_secret', stop.signal, 50, 50)
  t.after(async () => { stop.abort(); server.closeAllConnections(); await new Promise(end => server.close(end)); await running })
  await until(() => log().split('已連上 NekoLive').length === 3)
  assert.equal(seen[0].headers.authorization, 'Bearer nk_secret')
  assert(Number(new URL(seen[0].url, 'http://x').searchParams.get('limit')) === 100)
  assert.deepEqual(bridge.queue.map(one => one.name), ['變黃昏', '換車'])
  assert(log().includes('HTTP 429') && !log().includes('nk_secret'))
})
