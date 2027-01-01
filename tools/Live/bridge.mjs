// 把 Twitch 忠誠點數、YouTube 超級留言與 NekoLive 斗內變成遊戲事件。用法見 README.md。
// 觀眾寫的字只拿來顯示與比對名稱，寫進遊戲的內容全部來自「對應表.json」。
import {createHash} from 'node:crypto'
import {appendFileSync, existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync} from 'node:fs'
import {createServer} from 'node:net'
import {basename, dirname, join, resolve} from 'node:path'
import {createInterface} from 'node:readline'
import {setTimeout as wait} from 'node:timers/promises'
import {fileURLToPath} from 'node:url'

const Minute = 60_000
const Sources = ['twitch', 'youtube', '斗內']

/** 觀眾的暱稱要顯示在畫面上，先去掉看不見的字元、網址與不雅字。 */
export function clean(text, banned = [], most = 20) {
  const plain = String(text ?? '').normalize('NFKC').replace(/[\p{C}\p{Z}\s]+/gu, ' ').replace(/[<>{}%\\`|]/g, '').trim()
  const packed = plain.toLowerCase().replace(/[\s\p{P}\p{S}]/gu, '')
  if (!plain || /https?:|www\.|\.(com|net|tw|gg|tv|io|me|xyz)\b/i.test(plain) ||
    banned.some(word => word && packed.includes(word.toLowerCase()))) return '一位觀眾'
  const letters = [...plain]
  return letters.length > most ? letters.slice(0, most).join('') + '…' : plain
}

export function checkTable(table) {
  const wrong = []
  for (const [name, event] of Object.entries(table.事件 ?? {})) {
    if (typeof event.檔案 !== 'string' || basename(event.檔案) !== event.檔案 || !/^[^\\/:*?"<>|]+\.txt$/.test(event.檔案)) wrong.push(`事件「${name}」的檔案只能是 .txt 檔名`)
    if (typeof event.內容 !== 'string' && !(Array.isArray(event.輪流) && event.輪流.length > 1)) wrong.push(`事件「${name}」要有「內容」或兩個以上的「輪流」`)
    if (event.要先換成 !== undefined && !['機車', '汽車'].includes(event.要先換成)) wrong.push(`事件「${name}」的要先換成只能是機車或汽車`)
    if (!(event.冷卻秒 >= 0)) wrong.push(`事件「${name}」的冷卻秒要是 0 以上的數字`)
  }
  for (const rule of table.對應 ?? []) {
    if (!Sources.includes(rule.來源)) wrong.push(`對應的來源只能是 ${Sources.join('、')}`)
    if (!table.事件?.[rule.事件]) wrong.push(`對應裡的事件「${rule.事件}」不存在`)
    if (rule.來源 === 'twitch' ? !rule.獎勵名稱 : !(rule.最低台幣 > 0)) wrong.push(`${rule.來源} 的「${rule.事件}」少了獎勵名稱或最低台幣`)
  }
  for (const [name, event] of Object.entries(table.事件 ?? {})) {
    if (event.回報 !== undefined && !/^[^\\/:*?"<>|]+\.txt$/.test(event.回報)) wrong.push(`事件「${name}」的回報只能是 .txt 檔名`)
    if (event.幾秒後恢復 !== undefined && !(event.幾秒後恢復 > 0)) wrong.push(`事件「${name}」的幾秒後恢復要是大於 0 的數字`)
    if (event.佔用秒 !== undefined && !(event.佔用秒 >= 0)) wrong.push(`事件「${name}」的佔用秒要是 0 以上的數字`)
  }
  if (!table.更新資料夾) wrong.push('沒有寫更新資料夾')
  if (wrong.length) throw new Error('對應表.json 有錯：\n' + wrong.join('\n'))
  return table
}

/** 三個來源轉成同一種格式。看不懂時回傳 null。 */
export function fromTwitch(data) {
  if (!data?.id || !data.reward?.title) return null
  return {id: 'twitch:' + data.id, source: 'twitch', who: data.user_name, title: data.reward.title, cost: data.reward.cost, at: Date.parse(data.redeemed_at)}
}

export function fromYouTube(data) {
  const id = data?.eventId ?? data?.messageId ?? data?.id
  const micros = Number(data?.microAmount ?? data?.amountMicros)
  const currency = data?.currencyCode ?? data?.currency
  if (!id || !(micros > 0) || !currency) return null
  return {id: 'youtube:' + id, source: 'youtube', who: data.user?.name ?? data.userName, amount: micros / 1e6, currency, at: Date.parse(data.publishedAt)}
}

export function fromNeko(order) {
  if (!order?.order_id || !(order.amount > 0)) return null
  return {id: '斗內:' + order.order_id, source: '斗內', who: order.is_anonymous ? '匿名' : order.nickname, amount: order.amount,
    currency: order.currency ?? 'TWD', at: Date.parse(order.paid_at ?? order.created_at), test: order.is_test}
}

export class Bridge {
  constructor(folder, {now = Date.now, print = console.log} = {}) {
    Object.assign(this, {folder, now, print, seen: new Map(), queue: [], ready: {}, back: {}, warned: new Set()})
    mkdirSync(join(folder, '紀錄'), {recursive: true})
    this.reload()
    const state = join(folder, '紀錄', '狀態.json')
    if (existsSync(state)) {
      try {
        const old = JSON.parse(readFileSync(state, 'utf8'))
        this.seen = new Map(old.seen)
        this.queue = old.queue
        this.ready = old.ready
        this.waiting = old.waiting
        this.back = old.back ?? {}
      } catch {
        this.log('狀態檔壞了，重新開始')
      }
    }
  }

  get stopped() { return existsSync(join(this.folder, 'stop.txt')) }

  log(text) {
    const when = new Date(this.now())
    const day = when.toLocaleDateString('sv-SE'), line = `${day} ${when.toLocaleTimeString('sv-SE')} ${text}`
    this.print(line)
    appendFileSync(join(this.folder, '紀錄', day + '.txt'), line + '\n')
  }

  /** 同一個問題只記一次，恢復後再記一次。 */
  once(key, text) {
    if (this.warned.has(key)) return
    this.warned.add(key)
    this.log(text)
  }

  /** 對應表存檔後馬上生效。寫錯時繼續用上一份。 */
  reload() {
    const text = readFileSync(join(this.folder, '對應表.json'), 'utf8').replace(/^\uFEFF/, '')
    if (text === this.text) return
    this.text = text
    try {
      const table = checkTable(JSON.parse(text))
      if (this.table) this.log('對應表已更新')
      this.table = table
    } catch (error) {
      if (!this.table) throw error
      this.log(`${error.message}\n先繼續用上一份對應表`)
    }
  }

  save() {
    const old = this.now() - 48 * 60 * Minute
    for (const [id, at] of this.seen) if (at < old) this.seen.delete(id)
    this.replace(join(this.folder, '紀錄', '狀態.json'), JSON.stringify({seen: [...this.seen], queue: this.queue, ready: this.ready, waiting: this.waiting, back: this.back}))
  }

  /** 先寫好再換上去，遊戲不會讀到寫一半的檔案。遊戲剛好在讀時再試幾次。 */
  replace(path, text) {
    writeFileSync(path + '.tmp', text)
    for (let tries = 0; ; tries++) {
      try {
        return renameSync(path + '.tmp', path)
      } catch (error) {
        if (tries >= 20) throw error
        Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 25)
      }
    }
  }

  match(gift) {
    const usable = this.table.對應.filter(rule => rule.來源 === gift.source && this.table.事件[rule.事件].啟用 !== false)
    if (gift.source === 'twitch') return usable.find(rule => rule.獎勵名稱.trim() === gift.title.trim())?.事件
    const rate = gift.currency === 'TWD' ? 1 : this.table.匯率?.[gift.currency]
    if (!rate) return this.log(`沒有設定 ${clean(gift.currency)} 的匯率，請加進對應表`)
    const money = gift.amount * rate
    return usable.filter(rule => rule.最低台幣 <= money).sort((a, b) => b.最低台幣 - a.最低台幣)[0]?.事件
  }

  receive(gift) {
    if (!gift || this.seen.has(gift.id)) return
    this.seen.set(gift.id, this.now())
    const who = clean(gift.who, this.table.不顯示的字)
    const what = `${gift.source} ${who} ${gift.title ? clean(gift.title) + ' ' + gift.cost + ' 點' : gift.amount + ' ' + clean(gift.currency)}${gift.test ? '（測試）' : ''}`
    const late = this.now() - gift.at > (this.table.超過幾分鐘不補 ?? 10) * Minute
    const name = this.match(gift)
    const most = this.table.最多排隊 ?? 50
    if (this.stopped) this.log(`${what}：已全部停用，沒有觸發`)
    else if (late) this.log(`${what}：太久以前的，沒有觸發`)
    else if (!name) this.log(`${what}：沒有對應的事件`)
    else if (this.queue.length >= most) this.log(`${what}：排隊已滿 ${most} 個，沒有觸發「${name}」`)
    else {
      this.queue.push({name, who, id: gift.id})
      this.log(`${what}：排入「${name}」，前面還有 ${this.queue.length - 1} 個`)
    }
    this.save()
  }

  /** 遊戲會回報演了沒有。被略過，或遊戲根本沒讀到時排回最前面，最多試 3 次。
      遊戲讀到後會清空觸發檔；已清空卻沒回報，可能只是地圖還在載入，再等 5 分鐘，不重觸發以免演兩次。 */
  answer() {
    const {item, file, asked, until} = this.waiting
    const read = name => {
      const path = join(resolve(this.folder, this.table.更新資料夾), name)
      return existsSync(path) ? readFileSync(path, 'utf8').replace(/^\uFEFF/, '').trim() : ''
    }
    const said = read(file), going = /^排定|^略過 已經排定/.test(said), taken = !read(asked) || going  // 換路線不清空觸發檔，先回報排定
    if (/^(演出|進入)/.test(said)) this.log(`遊戲回報已${said.slice(0, 2)}「${item.name}」，${item.who}`)
    else if (said.startsWith('略過') && !going || this.now() >= until + (taken ? 5 * Minute : 0)) {
      const why = said ? clean(said, [], 60) : taken ? '遊戲讀到了但沒有回報' : '遊戲沒有讀到'
      const useless = taken && (going || !said.startsWith('略過')) || /沒有騎士模型|看不懂內容|沒有這條路線/.test(said)
      item.tries = (item.tries ?? 0) + 1
      if (item.tries < 3 && !useless) {
        this.queue.unshift(item)
        const rest = /正在走這條路線/.test(said) ? 150 : /載不出來/.test(said) ? 180 : 10
        this.ready[item.name] = this.now() + rest * 1000
        this.ready[''] = this.now() + 10_000
        this.log(`「${item.name}」沒有演出（${why}），${rest} 秒後再試`)
      } else this.log(`「${item.name}」試了 ${item.tries} 次，沒有演出（${why}），${item.who} 的這一筆請自行處理，編號 ${item.id}`)
    } else return
    this.waiting = undefined
    this.save()
  }

  /** 時間到了就恢復原樣。中途有人手動改過檔案時不動它。停用期間照樣恢復。 */
  restore() {
    for (const [file, {at, wrote, text}] of Object.entries(this.back)) {
      if (this.now() < at) continue
      const path = join(resolve(this.folder, this.table.更新資料夾), file)
      if (existsSync(path) && readFileSync(path, 'utf8').replace(/^\uFEFF/, '').trim() === wrote) {
        this.replace(path, text)
        this.log(`時間到，${file} 恢復成 ${text}`)
      }
      delete this.back[file]
      this.save()
    }
  }

  /** 每秒看一次，觸發最前面那個已經過了冷卻時間的事件。 */
  step() {
    this.reload()
    this.restore()
    if (this.waiting) this.answer()
    if (this.stopped) {
      if (this.queue.length) {
        this.log(`已全部停用，清掉排隊中的 ${this.queue.length} 個：${this.queue.map(one => `${one.who} ${one.name}`).join('、')}`)
        this.queue = []
        this.save()
      }
      return
    }
    if (this.waiting || this.now() < (this.ready[''] ?? 0)) return
    const at = this.queue.findIndex(one => this.now() >= (this.ready[one.name] ?? 0))
    if (at < 0) return
    const item = this.queue[at], {name, who} = item
    const event = this.table.事件[name]
    if (!event || event.啟用 === false) {
      this.queue.splice(at, 1)
      this.log(`「${name}」已經關掉，${who} 的這一個沒有觸發`)
      return this.save()
    }
    const folder = resolve(this.folder, this.table.更新資料夾), path = join(folder, event.檔案)
    if (!existsSync(folder)) return this.once('folder', `找不到遊戲的更新資料夾，先排著等：${folder}`)
    const now = file => existsSync(join(folder, file)) ? readFileSync(join(folder, file), 'utf8').replace(/^\uFEFF/, '').trim() : ''
    let text = event.內容
    if (event.輪流) text = event.輪流[(event.輪流.indexOf(now(event.檔案) || event.輪流[0]) + 1) % event.輪流.length]
    const before = this.back[event.檔案]?.text ?? now(event.檔案)  // 連續觸發時記得最早的樣子
    const ride = now('車輛.txt')
    const swap = event.要先換成 && ride && ride !== event.要先換成
    try {
      if (swap) this.replace(join(folder, '車輛.txt'), event.要先換成)
      else {
        if (event.回報) rmSync(join(folder, event.回報), {force: true})
        this.replace(path, text)
      }
    } catch (error) {
      return this.once('write', `寫不進 ${event.檔案}，先排著再試：${error.message}`)
    }
    this.warned.delete('folder')
    this.warned.delete('write')
    if (swap) {  // 遊戲 5 秒內換好車，這個事件留在原位，等一下再觸發
      this.ready[''] = this.now() + Math.max(this.table.每個事件至少間隔秒 ?? 10, 10) * 1000
      this.log(`「${name}」要先換成${event.要先換成}，10 秒後再觸發`)
      return this.save()
    }
    this.queue.splice(at, 1)
    this.ready[name] = this.now() + event.冷卻秒 * 1000
    this.ready[''] = this.now() + Math.max(this.table.每個事件至少間隔秒 ?? 10, event.佔用秒 ?? 0) * 1000
    if (event.回報) this.waiting = {item, file: event.回報, asked: event.檔案, until: this.ready['']}
    delete this.back[event.檔案]
    const later = event.恢復內容 ?? before
    if (event.幾秒後恢復 && later && later !== text) this.back[event.檔案] = {at: this.now() + event.幾秒後恢復 * 1000, wrote: text, text: later}
    writeFileSync(join(this.folder, '畫面文字.txt'), `${who} 觸發了 ${name}`)
    this.log(`觸發「${name}」，${who}，${event.檔案} 寫入 ${text}`)
    this.save()
  }

  stop(on) {
    if (on) writeFileSync(join(this.folder, 'stop.txt'), '')
    else rmSync(join(this.folder, 'stop.txt'), {force: true})
    this.log(on ? '全部停用' : '恢復')
  }
}

/** 「金鑰.local.txt」每行一個 名稱=值，# 開頭是說明。 */
export function readKeys(path) {
  if (!existsSync(path)) return {}
  return Object.fromEntries(readFileSync(path, 'utf8').replace(/^\uFEFF/, '').split(/\r?\n/)
    .filter(line => line.trim() && !line.trim().startsWith('#') && line.includes('='))
    .map(line => [line.slice(0, line.indexOf('=')).trim(), line.slice(line.indexOf('=') + 1).trim()]))
}

const Hash = text => createHash('sha256').update(text, 'utf8').digest('base64')

/** Streamer.bot 替我們登入 Twitch 與 YouTube，這裡只收它在本機送出的事件。 */
export async function listen(bridge, url, password, signal, again = 5000) {
  while (!signal.aborted) {
    await new Promise(done => {
      const socket = new WebSocket(url)
      const quit = () => socket.close()
      signal.addEventListener('abort', quit, {once: true})
      const subscribe = () => socket.send(JSON.stringify({request: 'Subscribe', id: 'live',
        events: {Twitch: ['RewardRedemption'], YouTube: ['SuperChat', 'SuperSticker']}}))
      let asked = false
      const start = hello => {
        if (asked) return
        asked = true
        if (!hello?.authentication || !password) return subscribe()
        const {salt, challenge} = hello.authentication
        socket.send(JSON.stringify({request: 'Authenticate', id: 'login', authentication: Hash(Hash(password + salt) + challenge)}))
      }
      const timer = setTimeout(start, 2000)  // 舊版不會先送 Hello
      socket.onmessage = ({data}) => {
        try {
          const got = JSON.parse(data)
          if (got.request === 'Hello') start(got)
          else if (got.id === 'login') {
            if (got.status === 'ok') subscribe()
            else bridge.once('bot', 'Streamer.bot 的密碼不對，請檢查金鑰檔')
          } else if (got.id === 'live') {
            if (got.status !== 'ok') return bridge.once('bot', 'Streamer.bot 不接受訂閱，請檢查它的 WebSocket 設定')
            bridge.warned.delete('bot')
            bridge.log('已連上 Streamer.bot（Twitch、YouTube）')
          } else if (got.event) {
            const gift = got.event.source === 'Twitch' ? fromTwitch(got.data) : fromYouTube(got.data)
            if (gift) bridge.receive(gift)
            else bridge.log(`看不懂的 ${clean(got.event.source)} ${clean(got.event.type)}，欄位：${clean(Object.keys(got.data ?? {}).join(' '), [], 300)}`)
          }
        } catch (error) {
          bridge.log('處理 Streamer.bot 的事件時出錯：' + error.message)
        }
      }
      socket.onclose = () => {
        clearTimeout(timer)
        signal.removeEventListener('abort', quit)
        if (!signal.aborted) bridge.once('bot', '沒有連上 Streamer.bot，每 5 秒重試')
        done()
      }
      socket.onerror = () => {}
    })
    await wait(again, null, {signal}).catch(() => {})
  }
}

/** 每 5 秒問一次 NekoLive。訂單建立後過一陣子才付款也找得到，所以往前看 2 小時。 */
export async function poll(bridge, base, key, signal, every = 5000, slow = 15000) {
  while (!signal.aborted) {
    let rest = every
    try {
      let cursor = ''
      const since = new Date(bridge.now() - 120 * Minute).toISOString()
      const found = []
      for (let page = 0; page < 5; page++) {
        const url = `${base}/me/orders?limit=100&since=${encodeURIComponent(since)}${cursor && '&cursor=' + encodeURIComponent(cursor)}`
        const answer = await fetch(url, {headers: {Authorization: 'Bearer ' + key}, signal: AbortSignal.any([signal, AbortSignal.timeout(15000)])})
        if (!answer.ok) {
          rest = Math.max(Number(answer.headers.get('retry-after')) * 1000 || 0, answer.status === 401 || answer.status === 403 ? slow * 4 : slow)
          throw new Error(answer.status === 401 ? '金鑰不對或已撤銷' : answer.status === 403 ? '金鑰沒有 orders:read 權限' : 'HTTP ' + answer.status)
        }
        const {data} = await answer.json()
        found.push(...data.orders)
        cursor = data.pagination?.has_more && data.pagination.next_cursor
        if (!cursor) break
      }
      if (bridge.warned.delete('neko') || !bridge.neko) bridge.log('已連上 NekoLive（斗內）')
      bridge.neko = true
      for (const order of found.reverse()) bridge.receive(fromNeko(order))
    } catch (error) {
      if (!signal.aborted) bridge.once('neko', `NekoLive 讀取失敗，會自動重試：${error.message}`)
    }
    await wait(rest, null, {signal}).catch(() => {})
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const folder = resolve(process.argv[2] ?? dirname(fileURLToPath(import.meta.url)))
  // 同時開兩個會重複觸發，用一個本機連接埠當記號
  await new Promise(done => createServer().once('error', () => {
    console.error('已經開著一個了，這個視窗可以關掉。')
    process.exit(1)
  }).listen(47811, '127.0.0.1', done))
  const bridge = new Bridge(folder)
  const keys = readKeys(join(folder, '金鑰.local.txt'))
  const {signal} = new AbortController()
  bridge.log(`開始${bridge.stopped ? '（目前是全部停用）' : ''}，事件：${Object.keys(bridge.table.事件).join('、')}`)
  listen(bridge, 'ws://127.0.0.1:8080/', keys.STREAMERBOT_PASSWORD, signal)
  if (keys.NEKOLIVE_KEY) poll(bridge, 'https://platform-api.nekolive.net/v1', keys.NEKOLIVE_KEY, signal)
  else bridge.log('金鑰檔沒有 NEKOLIVE_KEY，先不讀斗內')
  setInterval(() => {
    try { bridge.step() } catch (error) { bridge.once('step', '出錯，會繼續試：' + error.message) }
  }, 1000)
  console.log('輸入「停」全部停用，「開」恢復，或直接輸入事件名稱試觸發。')
  createInterface({input: process.stdin}).on('line', line => {
    const word = line.trim()
    if (word === '停' || word === '開') bridge.stop(word === '停')
    else if (bridge.table.事件[word]) {
      bridge.queue.push({name: word, who: '測試', id: 'test'})
      bridge.log(`手動排入「${word}」`)
    } else if (word) console.log('沒有這個事件')
  })
}
