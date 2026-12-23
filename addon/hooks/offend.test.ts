import { test, expect, mock } from 'claude-code/testing'
import { PHRASES_JSON } from './phrase_data'

// The off/end class (design review docs/review/design-offend.md, its REVD scenarios ported as written, plus the
// gated ones of fix-offend): a cut (a non-clear session end, a voice off) acts at its raise, never through the pump.
// The world below is register.test.ts's, with gates on the host calls (open, read, fill, start).

const PY = 'C:/Program Files/Python311/python.exe'
const CONFIG = { python: PY, log_dir: '%LOCALAPPDATA%/claude-voice-loop/logs', voice_submit: true }
const BENCH = 'C:\\dev\\claude-voice-loop-bench\\run-1'
const OUTSIDE = 'C:\\Users\\Sam\\project'
const EVENTS = BENCH + '\\events.jsonl'
const AUDIO = BENCH + '\\audio'
const FAKE = '["C:/Program Files/Python311/python.exe", "-u", "C:/dev/claude-voice-loop/tests/fake_helper.py", "C:/x/s.jsonl"]'
const COMPOSE = { model: 'm', promptModel: 'm', surfaces: ['terminal'], tools: [], outputStyle: null, traits: [] }
const VERSION = '2.1.352'

type Handle = { pieces: unknown[]; waiter: ((p: unknown) => void) | null; ops: Record<string, unknown>[]; closed: boolean }
type Opts = {
  env?: Record<string, string>
  files?: Record<string, string | null>
  base?: string
  writeFails?: boolean
  registerFails?: boolean
  // B6: a host call held open until this settles (a never-settling one stands for a hung host)
  closeWait?: Promise<void>
  quitWait?: Promise<void>
  // F-1: from the first speak on, every send to that helper is held until this settles (the host keeps sends in order)
  speakWait?: Promise<void>
  // revA: extra seams
  afterRead?: (w: { box: string }) => void
  readHang?: () => boolean
  fillGate?: () => Promise<void> | null
  submitCtl?: boolean
  startGate?: Promise<void>
  readWhileWaiting?: string
  openGate?: () => Promise<void> | null
  readGate?: () => Promise<void> | null
  fsReadGate?: () => Promise<void> | null
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const world = (on: any, o: Opts = {}) => {
  const clock = mock.clock(on, { now: 0 })
  mock.env(on, o.env ?? {})
  const files: Record<string, string | null> = {
    'voice-loop.config.json': JSON.stringify(CONFIG),
    'phrases.json': JSON.stringify(PHRASES_JSON),
    'checked-version.txt': VERSION + '\n',
    ...o.files,
  }
  const w = {
    clock,
    statuses: [] as string[],
    opens: [] as { argv: string[]; cwd?: string; env?: Record<string, string> }[],
    handles: [] as Handle[],
    tokens: [] as string[],
    calls: [] as string[],
    box: '',
    fills: [] as { text: string; mode: string }[],
    submits: [] as { text: string; origin: { asUser?: boolean } }[],
    submitMode: 'pending' as 'pending' | 'ok' | 'drop' | 'throw',
    refuse: (_e: { text: string; mode: string }) => false,
    fsReads: [] as string[],
    writes: {} as Record<string, string>,
    commands: [] as unknown[],
    files,
    waiting: false,
    submitResolvers: [] as ((v: unknown) => void)[],
  }
  const handle = (token: string): Handle => {
    let i = w.tokens.indexOf(token)
    if (i < 0) {
      w.tokens.push(token)
      i = w.tokens.length - 1
    }
    return w.handles[i]
  }
  const base = (p: string): string => p.replace(/^.*[\\/]/, '')
  on('session.start', async (_: unknown, e: { cwd: string }) => {
    if (o.startGate) await o.startGate
    return { cwd: e.cwd }
  })
  on('session.end', (_: unknown, e: { sessionId: string }) => ({ sessionId: e.sessionId }))
  on('session.state', (_: unknown, e: { status: string }) => { w.waiting = e.status === 'waiting'; return { status: e.status } })
  on('turn.complete', (_: unknown, e: { answer: string }) => ({ text: e.answer }))
  on('prompt.compose', () => ({ sections: [{ id: 'base', text: 'b', scope: 'session' }] }))
  on('command.run', () => ({ text: 'beneath' }))
  on('command.register', (_: unknown, e: unknown) => {
    w.commands.push(e)
    if (o.registerFails) throw new Error('name refused')
    return { value: { command: 'voice-loop' } }
  })
  on('ui.status', (_: unknown, e: { text: string }) => { w.statuses.push(e.text); return { value: undefined } })
  on('session.version', () => ({ value: { version: o.base ?? VERSION, base: o.base ?? VERSION, builtAt: 'x' } }))
  const fsRead = (path: string) => {
    w.fsReads.push(path)
    const text = files[base(path)]
    if (text === null || text === undefined) throw new Error('ENOENT: ' + path)
    return { value: text }
  }
  on('fs.read', (_: unknown, e: { path: string }) => {
    const fg = o.fsReadGate?.()
    return fg ? fg.then(() => fsRead(e.path)) : fsRead(e.path)
  })
  on('fs.write', (_: unknown, e: { path: string; text: string }) => {
    if (o.writeFails) throw new Error('disk full')
    w.writes[e.path] = e.text
    return { value: undefined }
  })
  on('process.open', async (_: unknown, e: { argv: string[]; cwd?: string; env?: Record<string, string> }) => {
    const og = o.openGate?.()
    if (og) await og
    w.opens.push(e)
    w.handles.push({ pieces: [], waiter: null, ops: [], closed: false })
    return { value: { token: 'H' + w.handles.length, pid: 100 + w.handles.length } }
  })
  on('process.read', (_: unknown, e: { token: string }) => {
    const h = handle(e.token)
    if (h.pieces.length > 0) return { value: h.pieces.shift() }
    return new Promise(resolve => { h.waiter = p => resolve({ value: p }) })
  })
  const held = new Set<string>()
  on('process.send', (_: unknown, e: { token: string; text: string }) => {
    handle(e.token).ops.push(JSON.parse(e.text))
    if (o.quitWait && JSON.parse(e.text).op === 'quit') return o.quitWait.then(() => ({ value: undefined }))
    if (o.speakWait && (held.has(e.token) || JSON.parse(e.text).op === 'speak')) {
      held.add(e.token)
      return o.speakWait.then(() => ({ value: undefined }))
    }
    return { value: undefined }
  })
  on('process.close', (_: unknown, e: { token: string }) => {
    const h = handle(e.token)
    w.calls.push('close')
    const closing = () => {
      h.closed = true
      if (h.waiter) {
        const f = h.waiter
        h.waiter = null
        f({ exit: { code: 1, signal: null } })
      }
      return { value: undefined }
    }
    return o.closeWait ? o.closeWait.then(closing) : closing()
  })
  on('prompt.read', () => {
    w.calls.push('read')
    if (o.readHang?.()) return new Promise(() => undefined)
    const rg = o.readGate?.()
    if (rg) return rg.then(() => ({ value: { text: w.box, cursor: w.box.length } }))
    const text = w.waiting && o.readWhileWaiting !== undefined ? o.readWhileWaiting : w.box
    const r = { value: { text, cursor: text.length } }
    o.afterRead?.(w)
    return r
  })
  on('prompt.fill', async (_: unknown, e: { text: string; mode: string }) => {
    w.fills.push({ text: e.text, mode: e.mode })
    w.calls.push(`fill:${e.mode}:${e.text}`)
    const g = o.fillGate?.()
    if (g) await g
    if (w.refuse(e)) return { isFilled: false }
    w.box = e.mode === 'append' ? w.box + e.text : e.text
    return { isFilled: true }
  })
  on('prompt.submit', (_: unknown, e: { text: string; origin: { asUser?: boolean } }) => {
    w.submits.push(e)
    w.calls.push('submit:' + e.text)
    if (w.submitMode === 'ok') return { text: e.text }
    if (w.submitMode === 'drop') return { drop: 'refused' }
    if (w.submitMode === 'throw') throw new Error('submit failed')
    if (o.submitCtl) return new Promise(r => { w.submitResolvers.push(r) })
    return new Promise(() => undefined)
  })

  const give = (i: number, piece: unknown) => {
    const h = w.handles[i]
    if (h.waiter) {
      const f = h.waiter
      h.waiter = null
      f(piece)
    } else {
      h.pieces.push(piece)
    }
  }
  return {
    w,
    clock,
    // one piece holding every line given
    emit: async (i: number, ...lines: unknown[]) => {
      give(i, { stream: 'stdout', text: lines.map(l => (typeof l === 'string' ? l : JSON.stringify(l)) + '\n').join('') })
      await clock.settle()
    },
    raw: async (i: number, text: string) => {
      give(i, { stream: 'stdout', text })
      await clock.settle()
    },
    exit: async (i: number) => {
      give(i, { exit: { code: 0, signal: null } })
      await clock.settle()
    },
    ops: (i: number) => w.handles[i].ops,
    last: () => w.statuses[w.statuses.length - 1],
    log: (path = EVENTS) => (w.writes[path] ?? '').split('\n').filter(l => l !== '').map(l => JSON.parse(l)),
  }
}

type World = ReturnType<typeof world>

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const start = async ($: any, t: World, cwd = OUTSIDE, isInteractive = true) => {
  await $.session.start({ cwd, surface: 'terminal', isInteractive })
  await t.clock.settle()
  // voice starts only with /voice-loop: typed when the start shows its hint
  if ((t.last() ?? '').includes('/voice-loop turns voice on')) await voice($, t)
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const voice = async ($: any, t: World, args = '') => {
  const r = await $.command.run({ command: 'voice-loop', args })
  await t.clock.settle()
  return r
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const end = async ($: any, t: World, reason: string) => {
  await $.session.end({ reason, sessionId: 's1' })
  await t.clock.settle()
}
// ================================ revA submit seam scenarios ================================
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const up = async ($: any, t: World) => {
  await start($, t)
  await t.emit(0, { ev: 'ready', protocol: 1 })
}
const tick = async (n = 20) => { for (let i = 0; i < n; i++) await new Promise(r => setTimeout(r, 0)) }

// ================================ revD off/end scenarios (design review) ================================
// Every expect states the clause-6 property; red on the unchanged code = defect present.

for (let k = 0; k < 25; k++) {
  test(`REVD-12 k=${k}: session.end(resume) raised ${k} ticks into /voice-loop on; no helper left open`, async ($, on) => {
    const t = world(on)
    await $.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true })
    await t.clock.settle()
    expect(t.last()).toMatch(/\/voice-loop turns voice on/) // witness: voice is off until the command
    const v = $.command.run({ command: 'voice-loop', args: '' } as never)
    await tick(k)
    const e = $.session.end({ reason: 'resume', sessionId: 's1' })
    await t.clock.advance(3000)
    await v
    await t.clock.advance(3000)
    await e
    await t.clock.settle()
    const left = t.w.handles.filter(h => !h.closed).length
    console.log(`REVD-12 k=${k} opens=${t.w.opens.length} left=${left} status=${t.last()}`)
    expect(left).toBe(0)
    expect(t.last()).toMatch(/voice off/)
  })
}

test('REVD-8b a read that never settles in a turn queued AHEAD of the end: quit at once, the hook returns, closed', async ($, on) => {
  let hang = false
  const t = world(on, { readHang: () => hang })
  await up($, t)
  hang = true
  void $.turn.complete({ answer: 'x', reason: 'answer', durationMs: 1, isAborted: false, turnId: 't1' })
  await t.clock.settle()
  let ended = false
  void $.session.end({ reason: 'resume', sessionId: 's1' }).then(() => { ended = true })
  await t.clock.settle()
  const quitAtOnce = t.ops(0).some(o => o.op === 'quit')
  await t.clock.advance(2000)
  await t.clock.settle()
  console.log('REVD-8b quit at once', quitAtOnce, 'ended', ended, 'closed', t.w.handles[0].closed, 'status', t.last())
  expect(quitAtOnce).toBe(true)
  expect(ended).toBe(true)
  expect(t.w.handles[0].closed).toBe(true)
})

test('REVD-off a read that never settles in a turn queued AHEAD of /voice-loop off: quit at once, closed', async ($, on) => {
  let hang = false
  const t = world(on, { readHang: () => hang })
  await up($, t)
  hang = true
  void $.turn.complete({ answer: 'x', reason: 'answer', durationMs: 1, isAborted: false, turnId: 't1' })
  await t.clock.settle()
  void $.command.run({ command: 'voice-loop', args: '' } as never)
  await t.clock.settle()
  const quitAtOnce = t.ops(0).some(o => o.op === 'quit')
  await t.clock.advance(2000)
  await t.clock.settle()
  console.log('REVD-off quit at once', quitAtOnce, 'closed', t.w.handles[0].closed)
  expect(quitAtOnce).toBe(true)
  expect(t.w.handles[0].closed).toBe(true)
})

test('REVD-open an end raised while /voice-loop on\'s $.process.open is in flight: the late helper is quit and closed', async ($, on) => {
  let release = () => undefined as void
  const gate = new Promise<void>(r => { release = r })
  const t = world(on, { openGate: () => gate })
  await $.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true })
  await t.clock.settle()
  const v = $.command.run({ command: 'voice-loop', args: '' } as never) // on: its open waits on the gate
  await tick(60)
  const e = $.session.end({ reason: 'resume', sessionId: 's1' })
  await tick(20)
  release()
  await tick(20)
  await t.clock.advance(3000)
  await v
  await t.clock.advance(3000)
  await e
  await t.clock.settle()
  const left = t.w.handles.filter(h => !h.closed).length
  console.log('REVD-open opens', t.w.opens.length, 'left', left, 'ops', JSON.stringify(t.w.handles[0]?.ops ?? null), 'status', t.last())
  expect(t.w.opens).toHaveLength(1) // witness: the open was in flight at the end and went through
  expect(t.ops(0).some(o => o.op === 'quit')).toBe(true)
  expect(left).toBe(0)
})

test('REVD-open-off /voice-loop off while $.process.open is in flight: the late helper is quit and closed', async ($, on) => {
  let release = () => undefined as void
  let gate: Promise<void> | null = null
  const t = world(on, { openGate: () => gate })
  await up($, t)
  await voice($, t) // off
  await t.clock.advance(3000)
  await t.clock.settle()
  gate = new Promise<void>(r => { release = r })
  const onP = $.command.run({ command: 'voice-loop', args: '' } as never) // on: its open waits on the gate
  await tick(60)
  const statusBefore = t.last()
  const offP = $.command.run({ command: 'voice-loop', args: '' } as never) // st is « starting »: an off
  await tick(20)
  release()
  await tick(20)
  await t.clock.advance(3000)
  await onP
  await offP
  await t.clock.advance(3000)
  await t.clock.settle()
  const left = t.w.handles.filter(h => !h.closed).length
  console.log('REVD-open-off status before the off', statusBefore, 'opens', t.w.opens.length, 'left', left, 'status', t.last())
  expect(left).toBe(0)
})

test('REVD-queued-on a /voice-loop on queued behind a held read, then an end that finishes first: nothing opens', async ($, on) => {
  let release = () => undefined as void
  let gate: Promise<void> | null = null
  const t = world(on, { readGate: () => gate })
  await up($, t)
  await voice($, t) // off
  await t.clock.advance(3000)
  await t.clock.settle()
  const opens0 = t.w.opens.length
  gate = new Promise<void>(r => { release = r })
  void $.turn.complete({ answer: 'x', reason: 'answer', durationMs: 1, isAborted: false, turnId: 't1' })
  await tick(20)
  gate = null
  const onP = $.command.run({ command: 'voice-loop', args: '' } as never) // an on, raised before the end
  await tick(20)
  const e = $.session.end({ reason: 'resume', sessionId: 's1' })
  await tick(20)
  release()
  await t.clock.advance(3000)
  await e
  await onP
  await t.clock.advance(3000)
  await t.clock.settle()
  console.log('REVD-queued-on opens after the end', t.w.opens.length - opens0, 'status', t.last())
  expect(t.w.opens.length - opens0).toBe(0)
  expect(t.last()).toMatch(/voice off/)
})

// ---- advisor round: a turn already in flight when the end's reduce lands outside the pump; the off's status ----

test('REVD-20 a text line whose turn is held at its read when a resume end lands: nothing lands in the box', async ($, on) => {
  let release = () => undefined as void
  let gate: Promise<void> | null = null
  const t = world(on, { readGate: () => gate })
  await up($, t)
  gate = new Promise<void>(r => { release = r })
  await t.emit(0, { ev: 'text', seq: 1, text: 'heard just before the end' })
  gate = null
  const e = $.session.end({ reason: 'resume', sessionId: 's1' })
  await tick(20)
  release()
  await t.clock.advance(3000)
  await e
  await t.clock.settle()
  console.log('REVD-20 fills', JSON.stringify(t.w.fills), 'box', JSON.stringify(t.w.box), 'status', t.last())
  expect(t.w.fills).toEqual([])
})

test('REVD-21 « send it » whose clear is held when a resume end lands: no submit', async ($, on) => {
  let release = () => undefined as void
  let gate: Promise<void> | null = null
  const t = world(on, { fillGate: () => gate })
  await up($, t)
  await t.emit(0, { ev: 'text', seq: 1, text: 'Create a file.' })
  gate = new Promise<void>(r => { release = r })
  await t.emit(0, { ev: 'cmd', seq: 2, name: 'send' })
  gate = null
  const e = $.session.end({ reason: 'resume', sessionId: 's1' })
  await tick(20)
  release()
  await t.clock.advance(3000)
  await e
  await t.clock.settle()
  console.log('REVD-21 calls', JSON.stringify(t.w.calls.slice(-4)), 'submits', t.w.submits.length, 'box', JSON.stringify(t.w.box), 'status', t.last())
  expect(t.w.submits).toHaveLength(0)
})

test('REVD-22 /voice-loop off behind a held turn: the status says voice off at once', async ($, on) => {
  let gate: Promise<void> | null = null
  const t = world(on, { readGate: () => gate })
  await up($, t)
  gate = new Promise<void>(() => undefined) // never settles
  void $.turn.complete({ answer: 'x', reason: 'answer', durationMs: 1, isAborted: false, turnId: 't1' })
  await tick(20)
  void $.command.run({ command: 'voice-loop', args: '' } as never)
  await tick(20)
  await t.clock.advance(2000)
  await t.clock.settle()
  console.log('REVD-22 status', t.last(), 'closed', t.w.handles[0].closed)
  expect(t.last()).toMatch(/voice off/)
})

test('REVD-23 a text line queued behind a held turn, then /voice-loop off: dropped and counted, or appended', async ($, on) => {
  let release = () => undefined as void
  let gate: Promise<void> | null = null
  const t = world(on, { readGate: () => gate })
  await up($, t)
  gate = new Promise<void>(r => { release = r })
  void $.turn.complete({ answer: 'x', reason: 'answer', durationMs: 1, isAborted: false, turnId: 't1' })
  await tick(20)
  gate = null
  await t.emit(0, { ev: 'text', seq: 1, text: 'said before the off' })
  const off = $.command.run({ command: 'voice-loop', args: '' } as never)
  const n = t.w.statuses.length
  await tick(20)
  release()
  await t.clock.advance(3000)
  await off
  await t.clock.settle()
  console.log('REVD-23 fills', JSON.stringify(t.w.fills), 'box', JSON.stringify(t.w.box), 'status', t.last())
  console.log('REVD-23 statuses after the off', JSON.stringify(t.w.statuses.slice(n)))
  expect(t.w.statuses.slice(n).every(s => /voice off/.test(s))).toBe(true)
  // ruled (ledger, class rulings): dropped and counted, never appended (README L9)
  expect(t.w.fills).toEqual([])
  expect(t.last()).toMatch(/1 heard text dropped/)
})

// ---- fix-offend: the round-B paths (S3's second read, S4's clear-result turn), gated on host calls ----

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const quitSent = (t: World): boolean => t.w.handles.length > 0 && t.ops(0).some(o => o.op === 'quit')

test('OFFEND-S3 an end raised while the send\'s second read is in flight: quit at once; no clear, no submit, counted', async ($, on) => {
  let release = () => undefined as void
  let armed = false
  let n = 0
  const gate = new Promise<void>(r => { release = r })
  const t = world(on, { readGate: () => (armed && ++n === 2 ? gate : null) })
  await up($, t)
  await t.emit(0, { ev: 'text', seq: 1, text: 'Create a file.' })
  armed = true
  await t.emit(0, { ev: 'cmd', seq: 2, name: 'send' }) // read 1: the turn's; read 2: S3's, held
  let ended = false
  void $.session.end({ reason: 'resume', sessionId: 's1' }).then(() => { ended = true })
  await tick(20)
  const quitAtOnce = quitSent(t)
  release()
  await t.clock.advance(3000)
  await t.clock.settle()
  console.log('OFFEND-S3 quit at once', quitAtOnce, 'ended', ended, 'fills', JSON.stringify(t.w.fills), 'submits', t.w.submits.length, 'status', t.last())
  expect(n).toBeGreaterThanOrEqual(2) // witness: the second read was reached and held
  expect(quitAtOnce).toBe(true)
  expect(t.w.fills.filter(f => f.mode === 'replace')).toEqual([])
  expect(t.w.submits).toHaveLength(0)
  expect(t.w.box).toBe('Create a file. ')
  expect(t.last()).toMatch(/voice off/)
  expect(t.last()).toMatch(/1 unsent text dropped/)
})

test('OFFEND-S4 an end raised while the send clear\'s result waits in its own turn: quit at once; no submit, counted', async ($, on) => {
  let release = () => undefined as void
  let armed = false
  let n = 0
  const gate = new Promise<void>(r => { release = r })
  const t = world(on, { readGate: () => (armed && ++n === 3 ? gate : null) })
  await up($, t)
  await t.emit(0, { ev: 'text', seq: 1, text: 'Create a file.' })
  armed = true
  await t.emit(0, { ev: 'cmd', seq: 2, name: 'send' }) // reads 1, 2; the clear; read 3: the result's turn, held
  const cleared = t.w.fills.some(f => f.mode === 'replace')
  void $.session.end({ reason: 'resume', sessionId: 's1' })
  await tick(20)
  const quitAtOnce = quitSent(t)
  release()
  await t.clock.advance(3000)
  await t.clock.settle()
  console.log('OFFEND-S4 cleared', cleared, 'quit at once', quitAtOnce, 'submits', t.w.submits.length, 'status', t.last())
  expect(cleared).toBe(true) // witness: the clear went through before the end
  expect(n).toBeGreaterThanOrEqual(3)
  expect(quitAtOnce).toBe(true)
  expect(t.w.submits).toHaveLength(0)
  expect(t.last()).toMatch(/voice off/)
  expect(t.last()).toMatch(/1 unsent text dropped/)
})

// SC2 (clause 3, E8 must-not): a dialog raised while the send clear's result turn reads the box: its hook has run
// before the submit is decided, so no submit is issued and the text is kept for when the dialog closes.
test('SC2 a dialog raised while the send clear-result turn reads the box: no submit, the text is kept', async ($, on) => {
  let release = () => undefined as void
  let armed = false
  let n = 0
  const gate = new Promise<void>(r => { release = r })
  const t = world(on, { readGate: () => (armed && ++n === 4 ? gate : null) })
  await up($, t)
  await t.emit(0, { ev: 'text', seq: 1, text: 'Create a file.' })
  armed = true
  // reads 1, 2; the clear (read 3: the kit's own, inside the fill); read 4: the result's turn, held
  await t.emit(0, { ev: 'cmd', seq: 2, name: 'send' })
  const cleared = t.w.fills.some(f => f.mode === 'replace')
  void $.session.state({ status: 'waiting', waitingFor: 'input needed' } as never)
  await tick(20)
  release()
  await t.clock.settle()
  console.log('SC2 cleared', cleared, 'reads', n, 'submits', JSON.stringify(t.w.submits.map(s => s.text)), 'status', t.last())
  expect(cleared).toBe(true) // witness: the clear went through before the dialog
  expect(n).toBeGreaterThanOrEqual(4) // witness: the result's read was reached and held
  expect(t.w.submits).toHaveLength(0)
  expect(t.last()).toMatch(/not sent: a dialog opened/)
})

// U1 (revC3-submit): the SC2 count returns to 0 once the `waiting` turn has reduced, so a later send goes in.
test('U1 after the SC2 dialog closes, a second voice send goes in', async ($, on) => {
  let release = () => undefined as void
  let armed = false
  let n = 0
  const gate = new Promise<void>(r => { release = r })
  const t = world(on, { readGate: () => (armed && ++n === 4 ? gate : null) })
  await up($, t)
  await t.emit(0, { ev: 'text', seq: 1, text: 'Create a file.' })
  armed = true
  await t.emit(0, { ev: 'cmd', seq: 2, name: 'send' })
  void $.session.state({ status: 'waiting', waitingFor: 'input needed' } as never)
  await tick(20)
  release()
  await t.clock.settle()
  expect(t.w.submits).toHaveLength(0) // witness: the first send was kept (SC2)
  await $.session.state({ status: 'idle' } as never)
  await t.clock.settle()
  await t.emit(0, { ev: 'cmd', seq: 3, name: 'send' })
  await t.clock.settle()
  console.log('U1 submits', JSON.stringify(t.w.submits.map(s => s.text)), 'status', t.last())
  expect(t.w.submits.map(s => s.text)).toEqual(['Create a file.'])
})

test('OFFEND-appends an end raised during the first of two appends of one turn: the second is never issued', async ($, on) => {
  let release = () => undefined as void
  let gate: Promise<void> | null = null
  const t = world(on, { fillGate: () => gate, submitCtl: true })
  await up($, t)
  await t.emit(0, { ev: 'text', seq: 1, text: 'First part.' })
  await t.emit(0, { ev: 'cmd', seq: 2, name: 'send' }) // cleared, submit pending
  await $.session.state({ status: 'waiting', waitingFor: 'a dialog' } as never)
  await t.clock.settle()
  await t.emit(0, { ev: 'text', seq: 3, text: 'Second part.' }) // held: a dialog is open
  t.w.submitResolvers[0]({ drop: 'refused' }) // the submit did not go in: back to `returning` (the dialog is open)
  await t.clock.settle()
  const before = t.w.fills.length
  gate = new Promise<void>(r => { release = r })
  await $.session.state({ status: 'idle' } as never) // two appends: the kept text, then the held one
  await t.clock.settle()
  gate = null
  void $.session.end({ reason: 'resume', sessionId: 's1' })
  await tick(20)
  release()
  await t.clock.advance(3000)
  await t.clock.settle()
  const after = t.w.fills.slice(before)
  console.log('OFFEND-appends fills after the dialog', JSON.stringify(after), 'status', t.last())
  expect(after).toHaveLength(1) // witness: the first append was issued and held
  expect(after[0].text).toMatch(/First part\./)
  expect(t.last()).toMatch(/voice off/)
  // both appends were pending at the end (the first already handed to the host: README L8)
  expect(t.last()).toMatch(/2 unsent texts dropped/)
})

for (const [name, opts] of [
  ['during its file read', 'fs'],
] as const) {
  test(`OFFEND-12 an end raised ${name} of /voice-loop on: nothing opens, voice off, /voice-loop exists`, async ($, on) => {
    let release = () => undefined as void
    let gate: Promise<void> | null = null
    const t = world(on, { fsReadGate: opts === 'fs' ? () => gate : undefined })
    await $.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true })
    await t.clock.settle()
    gate = new Promise<void>(r => { release = r })
    const reads = t.w.fsReads.length
    const v = $.command.run({ command: 'voice-loop', args: '' } as never) // on: its file read waits on the gate
    await tick(60)
    const e = $.session.end({ reason: 'resume', sessionId: 's1' })
    await tick(20)
    release()
    await t.clock.advance(3000)
    await v
    await e
    await t.clock.advance(3000)
    await t.clock.settle()
    console.log(`OFFEND-12 ${name} opens`, t.w.opens.length, 'commands', t.w.commands.length, 'reads', t.w.fsReads.length - reads, 'status', t.last())
    expect(t.w.fsReads.length).toBeGreaterThan(reads) // witness: the on's file read was held and went through
    expect(t.w.opens).toHaveLength(0)
    expect(t.w.commands).toHaveLength(1)
    expect(t.last()).toMatch(/voice off/)
    expect(t.last()).toMatch(/session ended/)
  })
}

test('OFFEND-off-on an on typed before an off whose cut it cannot see opens, an on typed before an end does not', async ($, on) => {
  // positive witness for REVD-queued-on: with no cut since its raise, a queued on still opens
  let release = () => undefined as void
  let gate: Promise<void> | null = null
  const t = world(on, { readGate: () => gate })
  await up($, t)
  await voice($, t) // off
  await t.clock.advance(3000)
  await t.clock.settle()
  const opens0 = t.w.opens.length
  gate = new Promise<void>(r => { release = r })
  void $.turn.complete({ answer: 'x', reason: 'answer', durationMs: 1, isAborted: false, turnId: 't1' })
  await tick(20)
  gate = null
  const onP = $.command.run({ command: 'voice-loop', args: '' } as never)
  await tick(20)
  release()
  await onP
  await t.clock.settle()
  console.log('OFFEND-off-on opens', t.w.opens.length - opens0, 'status', t.last())
  expect(t.w.opens.length - opens0).toBe(1)
  expect(t.last()).toMatch(/voice starting/)
})

// ---- fixB-submit: the two HOLDS-unpinned clauses of revC2-submit ----

// G-2 hoist: an end raised during a first start, before voice state exists, still marks the thread, so the
// /voice-loop on after it shows the next-thread note.
test('G-2 an end (resume) raised during the first session.start: the /voice-loop on after it shows the next-thread note', async ($, on) => {
  let release = () => undefined as void
  const gate = new Promise<void>(r => { release = r })
  const t = world(on, { startGate: gate })
  const s = $.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true })
  await tick(20)
  const statusesAtEnd = t.w.statuses.length
  await $.session.end({ reason: 'resume', sessionId: 's1' })
  release()
  await s
  await t.clock.settle()
  expect(statusesAtEnd).toBe(0) // witness: no voice state yet when the end was raised
  expect(t.last()).toBe('voice off · session ended')
  await voice($, t)
  console.log('G-2 status after the on', t.last())
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toBe('voice starting · spoken summaries may start only with the next thread (/clear)')
})

// The end hook stops the load timer itself: no tick turn (and no box read) after an end during « voice starting ».
test('keepTicker an end during « voice starting »: no load tick runs after it', async ($, on) => {
  const t = world(on)
  await start($, t)
  expect(t.last()).toBe('voice starting')
  const before = t.w.calls.filter(c => c === 'read').length
  await t.clock.advance(1000)
  await t.clock.settle()
  const ticked = t.w.calls.filter(c => c === 'read').length
  void $.session.end({ reason: 'resume', sessionId: 's1' })
  await t.clock.settle()
  const atEnd = t.w.calls.filter(c => c === 'read').length
  await t.clock.advance(5000)
  await t.clock.settle()
  const after = t.w.calls.filter(c => c === 'read').length
  console.log('keepTicker reads before', ticked, 'at end', atEnd, 'after', after, 'status', t.last())
  expect(ticked).toBeGreaterThan(before) // witness: the load timer ticked (a box read per tick) before the end
  expect(after).toBe(atEnd)
  expect(t.last()).toMatch(/^voice off/)
})
