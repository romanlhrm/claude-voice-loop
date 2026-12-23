import { test, expect, mock } from 'claude-code/testing'
import { register, onPromptEdit } from './register'
import { PHRASES_JSON } from './phrase_data'

// Task 8a: the wiring, through the kit (the test's hooks stand for the engine beneath the plugin), plus a fake-`$`
// harness for what the kit cannot reach: `prompt.edit` (preflight C7), refusal causes (a test hook's cause is
// stripped), and the exact `$.prompt.submit` argument (a test hook sees wait set to false for every plugin submit and
// never sees the person's-act words). Every « nothing happens » check has a positive witness in the same test: a
// skipped plugin hook would otherwise pass it vacuously.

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
  // D2-2: the host's process.open rejects, as for a python that cannot be found
  openFails?: boolean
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
  on('session.start', (_: unknown, e: { cwd: string }) => ({ cwd: e.cwd }))
  on('session.end', (_: unknown, e: { sessionId: string }) => ({ sessionId: e.sessionId }))
  on('session.state', (_: unknown, e: { status: string }) => ({ status: e.status }))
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
  on('fs.read', (_: unknown, e: { path: string }) => {
    w.fsReads.push(e.path)
    const text = files[base(e.path)]
    if (text === null || text === undefined) throw new Error('ENOENT: ' + e.path)
    return { value: text }
  })
  on('fs.write', (_: unknown, e: { path: string; text: string }) => {
    if (o.writeFails) throw new Error('disk full')
    w.writes[e.path] = e.text
    return { value: undefined }
  })
  on('process.open', (_: unknown, e: { argv: string[]; cwd?: string; env?: Record<string, string> }) => {
    w.opens.push(e)
    if (o.openFails) throw new Error('spawn C:/missing/python.exe ENOENT')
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
  on('prompt.read', () => { w.calls.push('read'); return { value: { text: w.box, cursor: w.box.length } } })
  on('prompt.fill', (_: unknown, e: { text: string; mode: string }) => {
    w.fills.push({ text: e.text, mode: e.mode })
    w.calls.push(`fill:${e.mode}:${e.text}`)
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
    // any piece as the host would give it (an exit piece with an error, a stderr piece)
    piece: async (i: number, piece: unknown) => {
      give(i, piece)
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
  // voice starts only with /voice-loop: typed when the start shows its hint (startOnly below is the start alone)
  if ((t.last() ?? '').includes('/voice-loop turns voice on')) await voice($, t)
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const voice = async ($: any, t: World, args = '') => {
  const r = await $.command.run({ command: 'voice-loop', args })
  await t.clock.settle()
  return r
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const turn = async ($: any, t: World, answer: string) => {
  await $.turn.complete({ answer, reason: 'answer', durationMs: 1, isAborted: false, turnId: 't1' })
  await t.clock.settle()
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const end = async ($: any, t: World, reason: string) => {
  await $.session.end({ reason, sessionId: 's1' })
  await t.clock.settle()
}
const helperRoot = (t: World): string => {
  const p = t.w.fsReads.find(r => r.endsWith('voice-loop.config.json')) as string
  return p.replace(/[\\/][^\\/]*$/, '')
}

// --- start and test mode -------------------------------------------------------------------------------------

test('/voice-loop after an interactive session.start opens the helper once, with the real command', async ($, on) => {
  const t = world(on)
  await start($, t)
  const root = helperRoot(t)
  expect(t.w.opens).toHaveLength(1)
  expect(t.w.opens[0].argv).toEqual([PY, '-E', '-s', '-u', '-m', 'helper.main', '--config', root + '\\voice-loop.config.json'])
  expect(t.w.opens[0].cwd).toBe(root)
  expect(t.w.opens[0].env).toEqual({ PYTHONIOENCODING: 'utf-8' })
  // that `root` is the parent of $.plugin.root is pinned by the fake-$ test below (the kit's root is the worktree's)
  expect(t.w.fsReads.some(p => p.toLowerCase() === (root + '\\phrases.json').toLowerCase())).toBe(true)
  expect(t.last()).toBe('voice starting')
  expect(t.w.commands).toEqual([expect.objectContaining({ name: 'voice-loop' })])
})

// B13-a: without `immediate`, a /voice-loop typed during a turn waits for the turn to end, so voice cannot be turned
// off by command mid-turn. The command submits nothing to Claude.
test('/voice-loop is registered to run at once, even while a turn is in flight (B13-a)', async ($, on) => {
  const t = world(on)
  await start($, t)
  expect(t.w.commands).toEqual([expect.objectContaining({ name: 'voice-loop', immediate: true })])
})

test('a refused command registration: the start goes on, voice off, the status says /voice-loop could not be registered', async ($, on) => {
  const t = world(on, { registerFails: true })
  await start($, t)
  expect(t.w.commands).toHaveLength(1)
  expect(t.w.opens).toHaveLength(0)
  expect(t.last()).toContain('/voice-loop could not be registered: voice stays off (see the log)')
  expect(t.w.statuses.some(s => s.includes('/voice-loop turns voice on'))).toBe(false)
})

test('a refused command registration in test mode with the helper off: voice still turns on', async ($, on) => {
  const t = world(on, { registerFails: true, env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: 'off' } })
  await start($, t, BENCH, true)
  expect(t.w.commands).toHaveLength(1)
  expect(t.w.opens).toHaveLength(0)
  expect(t.last()).toBe('TEST MODE · voice on')
})

test('a session that is not interactive, outside test mode: nothing opened, nothing composed', async ($, on) => {
  const t = world(on)
  await start($, t, OUTSIDE, false)
  const c = await $.prompt.compose(COMPOSE as never)
  expect(t.w.opens).toHaveLength(0)
  expect(t.w.statuses).toHaveLength(0)
  expect(t.w.commands).toHaveLength(0)
  // positive witness: the beneath section came through, and only it
  expect(c.sections.map((s: { id: string }) => s.id)).toEqual(['base'])
})

test('test mode with the helper off, interactive or not: nothing opened, section composed, no timer', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: 'off', VOICE_LOOP_EVENT_LOG: EVENTS } })
  await start($, t, BENCH, false)
  const c = await $.prompt.compose(COMPOSE as never)
  expect(c.sections.map((s: { id: string }) => s.id)).toEqual(['base', 'voice-loop:spoken'])
  expect(t.last()).toBe('TEST MODE · voice on')
  await turn($, t, 'Done.\n\n**Aloud:** I moved hello.txt.')
  const shown = t.w.statuses.length
  await t.clock.advance(91_000)
  expect(t.w.opens).toHaveLength(0)
  expect(t.w.statuses.length).toBe(shown)
  expect(t.last()).toBe('TEST MODE · voice on')
  // the speak text still reaches the event log
  const speaks = t.log().filter((l: { name?: string }) => l.name === 'helper.op').map((l: { op: unknown }) => l.op)
  expect(speaks).toEqual([{ op: 'speak', id: 's1', text: 'I moved hello.txt.', reply: true }])
})

test('test mode with the helper off, interactive: same', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: 'off' } })
  await start($, t, BENCH, true)
  const c = await $.prompt.compose(COMPOSE as never)
  expect(c.sections.map((s: { id: string }) => s.id)).toEqual(['base', 'voice-loop:spoken'])
  expect(t.w.opens).toHaveLength(0)
  expect(t.last()).toBe('TEST MODE · voice on')
})

test('test variables without VOICE_LOOP_TEST=1 are ignored: real helper, no audio folder, no file written', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_HELPER: FAKE, VOICE_LOOP_AUDIO_DIR: AUDIO, VOICE_LOOP_EVENT_LOG: EVENTS } })
  await start($, t, BENCH)
  expect(t.w.opens).toHaveLength(1)
  expect(t.w.opens[0].argv).toEqual([PY, '-E', '-s', '-u', '-m', 'helper.main', '--config', helperRoot(t) + '\\voice-loop.config.json'])
  expect(Object.keys(t.w.writes)).toEqual([])
  expect(t.last()).toBe('voice starting')
})

test('VOICE_LOOP_TEST=1 in a folder outside the test root (the settings env case) is ignored', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: FAKE, VOICE_LOOP_AUDIO_DIR: AUDIO, VOICE_LOOP_EVENT_LOG: EVENTS } })
  await start($, t, OUTSIDE)
  expect(t.w.opens).toHaveLength(1)
  expect(t.w.opens[0].argv).toEqual([PY, '-E', '-s', '-u', '-m', 'helper.main', '--config', helperRoot(t) + '\\voice-loop.config.json'])
  expect(Object.keys(t.w.writes)).toEqual([])
  expect(t.last()).toBe('voice starting')
})

test('a folder that only looks under the test root is outside it', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: 'off' } })
  await start($, t, 'C:\\dev\\claude-voice-loop-bench\\..\\elsewhere')
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toBe('voice starting')
})

test('test mode under the root: real helper with --lock-path, --log-dir and --audio-dir inside the session folder', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_AUDIO_DIR: AUDIO, VOICE_LOOP_EVENT_LOG: EVENTS } })
  await start($, t, BENCH)
  expect(t.w.opens[0].argv).toEqual([PY, '-E', '-s', '-u', '-m', 'helper.main', '--config', helperRoot(t) + '\\voice-loop.config.json',
    '--lock-path', BENCH + '\\voice-loop-test\\mic.lock', '--log-dir', BENCH + '\\voice-loop-test\\logs', '--audio-dir', AUDIO])
  expect(t.last()).toBe('TEST MODE · voice starting')
})

test('test mode, real helper, no audio folder: nothing opened (K4)', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1' } })
  await start($, t, BENCH)
  expect(t.w.opens).toHaveLength(0)
  expect(t.last()).toBe('TEST MODE · voice off · no audio folder (VOICE_LOOP_AUDIO_DIR)')
})

test('test mode, a VOICE_LOOP_HELPER that is not a JSON list of strings: nothing opened, the variable named (C2)', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: 'python fake.py' } })
  await start($, t, BENCH)
  expect(t.w.opens).toHaveLength(0)
  expect(t.last()).toBe('TEST MODE · voice off · VOICE_LOOP_HELPER is not a JSON list of strings')
})

test('test mode, replacement helper: its argv as given, in the repo folder', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: FAKE } })
  await start($, t, BENCH)
  expect(t.w.opens[0].argv).toEqual(JSON.parse(FAKE))
  expect(t.w.opens[0].cwd).toBe(helperRoot(t))
})

// --- files and version ---------------------------------------------------------------------------------------

for (const [name, file, text] of [
  ['missing', 'voice-loop.config.json', null],
  ['unparsable', 'voice-loop.config.json', '{ python: '],
  ['without python', 'voice-loop.config.json', '{"voice_submit": true}'],
  ['missing', 'phrases.json', null],
  ['unparsable', 'phrases.json', '{"send": ['],
  ['empty', 'phrases.json', '{}'],
  ['all lists empty', 'phrases.json', '{"send": [], "scratch": [" "]}'],
] as const) {
  test(`a ${file} that is ${name}: nothing opened, the status names the file`, async ($, on) => {
    const t = world(on, { files: { [file]: text } })
    await start($, t)
    expect(t.w.opens).toHaveLength(0)
    expect(t.last()).toStartWith('voice off · ')
    expect(t.last()).toContain(file)
    // /voice says so too, and still opens nothing
    const r = await voice($, t)
    expect(r.text).toContain(file)
    expect(t.w.opens).toHaveLength(0)
  })
}

test('checked-version.txt differs from the running base: « not checked on this version »', async ($, on) => {
  const t = world(on, { base: '2.1.400' })
  await start($, t)
  expect(t.last()).toBe('voice starting · not checked on this version')
})

test('checked-version.txt empty or missing: not checked (S7); equal: no note', async ($, on) => {
  const t = world(on, { files: { 'checked-version.txt': '  \n' } })
  await start($, t)
  expect(t.last()).toBe('voice starting · not checked on this version')
})

test('checked-version.txt missing: not checked', async ($, on) => {
  const t = world(on, { files: { 'checked-version.txt': null } })
  await start($, t)
  expect(t.last()).toBe('voice starting · not checked on this version')
})

// --- voice starts only with /voice-loop (Roman, 19 Dec) ---------------------------------------------------------
// A session.start, whatever its source (first, a reload, after a /resume), with or without a /voice-loop before it,
// opens nothing and shows voice off with the hint; /voice-loop after it opens exactly one helper (the witness).

const HINT = 'voice off · /voice-loop turns voice on'
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const startOnly = async ($: any, t: World, cwd = OUTSIDE, isInteractive = true) => {
  await $.session.start({ cwd, surface: 'terminal', isInteractive })
  await t.clock.settle()
}

for (const source of ['first', 'reload', 'resume'] as const) {
  for (const prior of source === 'first' ? [false] : [false, true]) {
    test(`VS a ${source} session.start${prior ? ' after a /voice-loop on' : ''}: nothing opens, voice off with the hint; /voice-loop opens one`, async ($, on) => {
      const t = world(on)
      // a stop of a live helper waits up to its 2 s bound on the test clock
      const settled = async (p: Promise<unknown>) => {
        await t.clock.advance(3000)
        await p
        await t.clock.settle()
      }
      if (source !== 'first') {
        await startOnly($, t)
        if (prior) await voice($, t)
        if (source === 'resume') await settled($.session.end({ reason: 'resume', sessionId: 's1' }))
      }
      const opens = t.w.opens.length
      await settled($.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true }))
      expect(t.w.opens.length).toBe(opens)
      expect(opens).toBe(prior ? 1 : 0)
      expect(t.w.handles.filter(h => !h.closed)).toHaveLength(0)
      expect(t.last()).toBe(HINT)
      // the witness: /voice-loop then opens exactly one helper
      await voice($, t)
      expect(t.w.opens.length).toBe(opens + 1)
      expect(t.last()).toMatch(/^voice starting/)
    })
  }
}

test('VS VOICE_LOOP_HELPER=off without VOICE_LOOP_TEST=1, in the test root: voice off with the hint, nothing opens', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_HELPER: 'off' } })
  await startOnly($, t, BENCH)
  expect(t.w.opens).toHaveLength(0)
  expect(t.last()).toBe(HINT)
  await voice($, t)
  expect(t.w.opens).toHaveLength(1)
})

// --- reading the helper --------------------------------------------------------------------------------------

test('two lines in one piece, and one line in two pieces: exactly the right events, no bad line', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: FAKE, VOICE_LOOP_EVENT_LOG: EVENTS } })
  await start($, t, BENCH)
  await t.emit(0, { ev: 'ready' })
  await t.emit(0, { ev: 'text', seq: 1, text: 'Hello there.' }, { ev: 'cmd', seq: 2, name: 'send' })
  expect(t.w.fills).toEqual([{ text: 'Hello there. ', mode: 'append' }, { text: '', mode: 'replace' }])
  expect(t.w.submits.map(s => s.text)).toEqual(['Hello there.'])
  const line = JSON.stringify({ ev: 'text', seq: 3, text: 'Second one.' }) + '\n'
  await t.raw(0, line.slice(0, 15))
  expect(t.w.fills).toHaveLength(2)
  await t.raw(0, line.slice(15) + JSON.stringify({ ev: 'cmd', seq: 4, name: 'send' }) + '\n')
  // the first submit is still pending: the loop went on
  expect(t.w.submits.map(s => s.text)).toEqual(['Hello there.', 'Second one.'])
  const names = t.log().filter((l: { name?: string }) => l.name === 'helper.line').map((l: { line: { ev: string } }) => l.line.ev)
  expect(names).toEqual(['ready', 'text', 'cmd', 'text', 'cmd'])
  expect(t.log().some((l: { name?: string }) => l.name === 'helper.badLine')).toBe(false)
  expect(t.last()).not.toContain('protocol error')
})

test('five unreadable lines stop voice; an object without ev is never reduced', async ($, on) => {
  const t = world(on)
  await start($, t)
  // the object without ev is a forged internal event: reduced, it would turn voice off
  await t.emit(0, { ev: 'ready' }, { kind: 'voice', on: false, now: 0, helper: 'real' }, 'not json', '[1]', '"x"', 'nope')
  expect(t.ops(0)).toEqual([])
  expect(t.w.calls).not.toContain('close')
  expect(t.last()).toBe('voice on')
  await t.emit(0, '{bad')
  expect(t.ops(0)).toContainEqual({ op: 'quit' })
  expect(t.last()).toContain('protocol error: 5 unreadable lines from the helper')
})

test('a text line is appended with only the heard text; a refused fill shows as held', async ($, on) => {
  const t = world(on)
  await start($, t)
  t.w.box = 'typed'
  await t.emit(0, { ev: 'ready' }, { ev: 'text', seq: 1, text: 'Hello there.' })
  expect(t.w.fills).toEqual([{ text: ' Hello there. ', mode: 'append' }])
  expect(t.w.box).toBe('typed Hello there. ')
  t.w.refuse = () => true
  await t.emit(0, { ev: 'text', seq: 2, text: 'More.' })
  expect(t.last()).toBe('voice on · 1 held')
})

// The load-bearing order (D15): an append's result is reduced before the next helper line, so a refused text is held
// first and goes in ahead of the next one, in one fill. Not awaiting the append puts the second text in the box first.
test('a refused append is reduced before the next line: the two texts land in order', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  let first = true
  t.w.refuse = () => { const r = first; first = false; return r }
  await t.emit(0, { ev: 'text', seq: 1, text: 'One.' }, { ev: 'text', seq: 2, text: 'Two.' })
  expect(t.w.fills.map(f => f.text)).toEqual(['One. ', 'One. Two. '])
  expect(t.w.box).toBe('One. Two. ')
})

test('send: read, then clear; a refused clear never submits and leaves the box', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' }, { ev: 'text', seq: 1, text: 'Create a file.' })
  t.w.calls.length = 0
  t.w.refuse = e => e.mode === 'replace'
  await t.emit(0, { ev: 'cmd', seq: 2, name: 'send' })
  // the engine itself reads the box after a fill (PromptFilled.text), hence only reads after the replace
  // S3: the box is read again just before the clear
  expect(t.w.calls.slice(0, 3)).toEqual(['read', 'read', 'fill:replace:'])
  expect(t.w.calls.slice(3).every(c => c === 'read')).toBe(true)
  expect(t.w.submits).toHaveLength(0)
  expect(t.w.box).toBe('Create a file. ')
  expect(t.last()).toBe('voice on · not sent: the clear was refused')
})

test('send: after the clear, one submit as the user with the text trimmed at the end', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' }, { ev: 'text', seq: 1, text: 'Create a file.' })
  t.w.calls.length = 0
  await t.emit(0, { ev: 'cmd', seq: 2, name: 'send' })
  expect(t.w.calls.slice(0, 3)).toEqual(['read', 'read', 'fill:replace:'])
  expect(t.w.calls.indexOf('submit:Create a file.')).toBeGreaterThan(2)
  expect(t.w.submits).toHaveLength(1)
  expect(t.w.submits[0].text).toBe('Create a file.')
  expect(t.w.submits[0].origin.asUser).toBe(true)
  expect(t.w.box).toBe('')
  expect(t.ops(0)).toContainEqual({ op: 'tone', name: 'sent' })
  expect(t.last()).toBe('voice on · sending')
})

for (const mode of ['drop', 'throw'] as const) {
  test(`a submit that does not go in (${mode}) appends the text back`, async ($, on) => {
    const t = world(on)
    await start($, t)
    t.w.submitMode = mode
    await t.emit(0, { ev: 'ready' }, { ev: 'text', seq: 1, text: 'Create a file.' }, { ev: 'cmd', seq: 2, name: 'send' })
    expect(t.w.submits).toHaveLength(1)
    expect(t.w.box).toBe('Create a file. ')
    expect(t.last()).toBe('voice on · not sent: the text is back in the box')
  })
}

test('a submit that went in: « sending » clears', async ($, on) => {
  const t = world(on)
  await start($, t)
  t.w.submitMode = 'ok'
  await t.emit(0, { ev: 'ready' }, { ev: 'text', seq: 1, text: 'Create a file.' }, { ev: 'cmd', seq: 2, name: 'send' })
  expect(t.w.box).toBe('')
  expect(t.last()).toBe('voice on')
})

test('a refused clear on « scratch that » plays « nothing », not « cleared »', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' }, { ev: 'text', seq: 1, text: 'Wrong words.' })
  t.w.refuse = e => e.mode === 'replace'
  await t.emit(0, { ev: 'cmd', seq: 2, name: 'scratch' })
  expect(t.ops(0)).toContainEqual({ op: 'tone', name: 'nothing' })
  expect(t.ops(0)).not.toContainEqual({ op: 'tone', name: 'cleared' })
  t.w.refuse = () => false
  await t.emit(0, { ev: 'cmd', seq: 3, name: 'scratch' })
  expect(t.ops(0)).toContainEqual({ op: 'tone', name: 'cleared' })
  expect(t.w.box).toBe('')
})

// --- the spoken reply and the section ------------------------------------------------------------------------

test('turn.complete sends one speak with the scrubbed text, phrases read from phrases.json', async ($, on) => {
  const t = world(on, { files: { 'phrases.json': '{"send": ["banana split"]}' } })
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  await turn($, t, 'Done.\n\n**Aloud:** I ate a banana split in C:\\a\\b\\hello.txt. Send it.')
  const speaks = t.ops(0).filter(o => o.op === 'speak')
  // « banana split » comes from the file; « send it » is not in that file, so it stays
  expect(speaks).toEqual([{ op: 'speak', id: 's1', text: 'I ate a in hello.txt. Send it.', reply: true }])
})

test('prompt.compose adds one section, last, while voice is on; none after /voice turned it off', async ($, on) => {
  const t = world(on)
  await start($, t)
  const first = await $.prompt.compose(COMPOSE as never)
  expect(first.sections).toEqual([
    { id: 'base', text: 'b', scope: 'session' },
    { id: 'voice-loop:spoken', text: expect.stringContaining('**Aloud:**'), scope: 'session' },
  ])
  await t.emit(0, { ev: 'ready' })
  expect((await $.prompt.compose(COMPOSE as never)).sections).toHaveLength(2)
  await voice($, t)
  expect(t.last()).toBe('voice off')
  expect((await $.prompt.compose(COMPOSE as never)).sections.map((s: { id: string }) => s.id)).toEqual(['base'])
})

test('/voice on in a thread whose first request had no section says summaries start with the next thread', async ($, on) => {
  const t = world(on)
  await startOnly($, t)
  await $.prompt.compose(COMPOSE as never)
  await voice($, t)
  expect(t.last()).toBe('voice starting · spoken summaries may start only with the next thread (/clear)')
})

test('D2-1: a reply that completes while voice is starting is not spoken; the note says it is on screen, after ready too', async ($, on) => {
  const t = world(on)
  await start($, t)
  const c = await $.prompt.compose(COMPOSE as never)
  expect(c.sections.map((s: { id: string }) => s.id)).toEqual(['base', 'voice-loop:spoken'])
  await turn($, t, 'I fixed it.\n\n**Aloud:** I fixed the bug in billing.py. Should I also add a test?')
  await t.emit(0, { ev: 'ready', protocol: 1, load_s: 9, rss_mb: 900 }, { ev: 'state', state: 'listening' })
  expect(t.ops(0)).toEqual([])
  expect(t.last()).toBe('listening · a reply came while voice was starting; it is on screen')
  expect((await voice($, t, 'status')).text).toContain('misses: 0')
})

test('C4-R1: a fatal error line, a reply while starting, then the exit: the final note keeps the error code', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'error', code: 'model_missing', detail: 'stt model not found' })
  await turn($, t, 'Done.\n\n**Aloud:** Done.')
  await t.exit(0)
  expect(t.last()).toBe('voice stopped · model_missing: stt model not found; log: %LOCALAPPDATA%\\claude-voice-loop\\logs\\helper.log')
})

test('C4-R1: the next-thread note is kept when a reply comes while starting, also after ready', async ($, on) => {
  const t = world(on)
  await startOnly($, t)
  await $.prompt.compose(COMPOSE as never)
  await voice($, t)
  await turn($, t, 'Done.')
  await t.emit(0, { ev: 'ready' }, { ev: 'state', state: 'listening' })
  expect(t.last()).toBe('listening · spoken summaries may start only with the next thread (/clear)')
})

test('C4-O2: the while-starting note goes when a later reply is spoken', async ($, on) => {
  const t = world(on)
  await start($, t)
  await $.prompt.compose(COMPOSE as never)
  await turn($, t, 'Done.\n\n**Aloud:** Done.')
  await t.emit(0, { ev: 'ready' }, { ev: 'state', state: 'listening' })
  expect(t.last()).toBe('listening · a reply came while voice was starting; it is on screen')
  await turn($, t, 'Done.\n\n**Aloud:** Done again.')
  expect(t.ops(0).map(o => o.op)).toEqual(['speak'])
  expect(t.last()).toBe('listening')
})

test('/voice status prints the state, the miss count and the log path', async ($, on) => {
  const t = world(on, { env: { LOCALAPPDATA: 'C:\\Users\\R\\AppData\\Local' } })
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  await turn($, t, 'No marker here.')
  const r = await voice($, t, 'status')
  // m4: the literal folder name, never the environment's LOCALAPPDATA (the helper resolves the known folder)
  expect(r.text).toBe('voice on\nmisses: 1\nlog: %LOCALAPPDATA%\\claude-voice-loop\\logs\\helper.log')
  expect(t.w.opens).toHaveLength(1)
})

test('test mode: an event log outside the test root is ignored, and the status line says so (m5)', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: 'off', VOICE_LOOP_EVENT_LOG: OUTSIDE + '\\events.jsonl' } })
  await start($, t, BENCH)
  expect(t.last()).toBe('TEST MODE · voice on · event log ignored: outside the test root')
  expect(t.w.writes).toEqual({})
})

// --- ends, exits and timers ----------------------------------------------------------------------------------

test('session.end with reason clear sends nothing; voice goes on', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  await end($, t, 'clear')
  expect(t.ops(0)).toEqual([])
  expect(t.w.calls).not.toContain('close')
  await t.emit(0, { ev: 'text', seq: 1, text: 'Still here.' })
  expect(t.w.box).toBe('Still here. ')
})

for (const reason of ['resume', 'prompt_input_exit', 'other', 'unload']) {
  test(`session.end with reason ${reason}: quit, close, « voice off », never « listening »`, async ($, on) => {
    const t = world(on)
    await start($, t)
    await t.emit(0, { ev: 'ready' }, { ev: 'state', state: 'listening' })
    expect(t.last()).toBe('listening')
    const before = t.w.statuses.length
    let settled = false
    const ending = $.session.end({ reason, sessionId: 's1' } as never).then(() => { settled = true })
    await t.clock.settle()
    expect(t.ops(0)).toEqual([{ op: 'quit' }])
    expect(t.w.calls).not.toContain('close')
    // the end waits for the helper's quit (m1)
    expect(settled).toBe(false)
    await t.clock.advance(2000)
    await ending
    expect(t.w.calls).toContain('close')
    expect(t.last()).toBe('voice off')
    expect(t.w.statuses.slice(before).some(s => s.includes('listening'))).toBe(false)
  })
}

test('/voice off: quit, then close as soon as the helper exits', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  await voice($, t)
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  expect(t.w.calls).not.toContain('close')
  await t.exit(0)
  expect(t.w.calls).toContain('close')
  expect(t.last()).toBe('voice off')
})

test('a line read from a closed, earlier helper is dropped', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  await voice($, t)
  await voice($, t)
  expect(t.w.opens).toHaveLength(2)
  await t.emit(1, { ev: 'ready' })
  await t.emit(0, { ev: 'text', seq: 1, text: 'Old helper.' })
  expect(t.w.fills).toEqual([])
  await t.emit(1, { ev: 'text', seq: 1, text: 'New helper.' })
  expect(t.w.fills).toEqual([{ text: 'New helper. ', mode: 'append' }])
})

test('a heard text from a closed, earlier helper is counted on the status line; its other lines are not (m6)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  await voice($, t)
  await t.emit(0, { ev: 'state', state: 'listening' })
  expect(t.last()).toBe('voice off')
  await t.emit(0, { ev: 'text', seq: 1, text: 'Late words.' })
  expect(t.w.fills).toEqual([])
  expect(t.last()).toBe('voice off · 1 heard text dropped: its helper was stopped')
  await t.emit(0, { ev: 'text', seq: 2, text: 'More late words.' })
  expect(t.last()).toBe('voice off · 2 heard texts dropped: its helper was stopped')
})

test('a dropped late text never hides the new helper\'s fatal cause through its exit (m6 with I1)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  await voice($, t)
  await voice($, t)
  await t.emit(1, { ev: 'error', code: 'bad_config', detail: 'd' })
  await t.emit(0, { ev: 'text', seq: 1, text: 'Late words.' })
  await t.exit(1)
  expect(t.last()).toBe('voice stopped · bad_config: d; log: %LOCALAPPDATA%\\claude-voice-loop\\logs\\helper.log · 1 heard text dropped: its helper was stopped')
})

// R3: the count belongs to one stop. It is reset where voice starts, so a later status never names a stopped helper.
test('the dropped-text count is reset at each voice start: off, 1 late text, on, off, 1 late text (R3)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  await voice($, t)
  await t.emit(0, { ev: 'text', seq: 1, text: 'Late words.' })
  expect(t.last()).toBe('voice off · 1 heard text dropped: its helper was stopped')
  await voice($, t)
  expect(t.w.opens).toHaveLength(2)
  expect(t.last()).toBe('voice starting')
  await t.emit(1, { ev: 'ready' })
  await voice($, t)
  await t.emit(1, { ev: 'text', seq: 1, text: 'Late again.' })
  expect(t.last()).toBe('voice off · 1 heard text dropped: its helper was stopped')
})

// N-7: start() resets the count itself, which a second start (no voice-on dispatch) shows: the count of the stopped
// helper must not follow into the new start's status.
test('a second session.start resets the dropped-text count: no stale « heard text dropped » (N-7)', async ($, on) => {
  const t = world(on)
  await startOnly($, t)
  await voice($, t)
  await t.emit(0, { ev: 'ready' })
  await voice($, t)
  await t.emit(0, { ev: 'text', seq: 1, text: 'Late words.' })
  expect(t.last()).toBe('voice off · 1 heard text dropped: its helper was stopped')
  await startOnly($, t)
  expect(t.last()).toBe(HINT)
})

// R4: fail-closed, never a helper for a session that is ending. The second start is parked behind the old helper's
// stop; the end queued meanwhile must keep it from spawning one.
test('a session.end queued while a second start waits for the old helper\'s stop: no new helper is spawned (R4)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  const before = t.w.statuses.length
  const again = $.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  const ending = $.session.end({ reason: 'other', sessionId: 's1' } as never)
  await t.clock.settle()
  await t.clock.advance(2000)
  await again
  await ending
  expect(t.w.handles[0]?.closed).toBe(true)
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toBe('voice off')
  // R5: the start gives way to the end; it never shows « voice starting » with nothing opened.
  expect(t.w.statuses.slice(before).some(s => s.startsWith('voice starting'))).toBe(false)
})

// f2feb50 (fix round 3): an end raised during the second start's stop wins: that start replaces no voice state and
// registers nothing (its config is already written, N-2), so the end's own turn counts and says what it drops.
test('a session.end raised during a second start\'s stop: the start gives way, replacing no voice state and registering nothing (R4, f2feb50)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  expect(t.w.commands).toHaveLength(1)
  const before = t.w.statuses.length
  const again = $.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  const ending = $.session.end({ reason: 'other', sessionId: 's1' } as never)
  await t.clock.settle()
  await t.clock.advance(2000)
  await again
  await ending
  expect(t.w.opens).toHaveLength(1)
  expect(t.w.commands).toHaveLength(1)
  expect(t.w.statuses.slice(before).some(s => s.includes('session ended'))).toBe(false)
  expect(t.last()).toBe('voice off')
})

test('a second session.start with a live helper stops the old one first: quit, then close; it opens nothing (m3)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  const again = $.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  expect(t.w.opens).toHaveLength(1)
  await t.clock.advance(2000)
  await again
  expect(t.w.handles[0]?.closed).toBe(true)
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toBe(HINT)
})

// R5 (clause 6): the live helper is quit, and its close issued, before the state is replaced: « voice off » never
// shows during the stop.
test('a second session.start: « voice off » shows only once the live helper is quit and its close issued (R5)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  expect(t.w.opens).toHaveLength(1)
  const before = t.w.statuses.length
  const again = $.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  expect(t.w.handles[0]?.closed).toBe(false)
  expect(t.w.statuses.slice(before).some(s => s.startsWith('voice off'))).toBe(false)
  await t.clock.advance(2000)
  await again
  expect(t.w.handles[0]?.closed).toBe(true)
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toBe(HINT)
  await end($, t, 'other')
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toBe('voice off')
})

// R5: the stop is one pump turn with the state's replacement, so a /voice-loop off then on typed during its 2 s cannot
// open a helper that the second start's « voice off » then hides.
test('a /voice-loop off then on during a second start\'s stop: no helper left open behind « voice off » (R5)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  const again = $.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  const off = voice($, t)
  await t.clock.settle()
  const back = voice($, t)
  await t.clock.settle()
  await t.clock.advance(2000)
  await again
  await off
  await back
  await t.clock.settle()
  expect(t.w.handles.filter(h => !h.closed)).toHaveLength(0)
  expect(t.w.opens).toHaveLength(1)
  // fix-offend (authorized): the off is a cut, so the second start that began before it gives way (kit-only: a live
  // reload is a new module); the second /voice-loop, typed while the first off was not reduced yet, is an off too
  expect(t.last()).toBe('voice off')
})

// R5 on the problem branch: a second start whose files now fail still quits the live helper and issues its close first.
test('a second session.start that hits a problem: the live helper is quit and its close issued first (R5)', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1' } })
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  const again = $.session.start({ cwd: BENCH, surface: 'terminal', isInteractive: true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  expect(t.w.handles[0]?.closed).toBe(false)
  await t.clock.advance(2000)
  await again
  expect(t.w.handles[0]?.closed).toBe(true)
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toContain('no audio folder')
})

// N1: a text the old helper sends while the second start waits for its stop is counted, and the count reaches the status.
test('a heard text from the old helper during start()\'s stop window reaches the status line (N1)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  const again = $.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  await t.emit(0, { ev: 'text', seq: 1, text: 'Late words.' })
  await t.clock.advance(2000)
  await again
  await t.clock.settle()
  expect(t.w.fills).toEqual([])
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toBe(HINT + ' · 1 heard text dropped: its helper was stopped')
})

// N3: a /voice-loop off typed during the stop window wins; the new start opens no helper after it.
test('a /voice-loop off typed during start()\'s stop window: the new start leaves no helper open after it (N3)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  const again = $.session.start({ cwd: OUTSIDE, surface: 'terminal', isInteractive: true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  const off = voice($, t)
  await t.clock.settle()
  await t.clock.advance(2000)
  await again
  await off
  await t.clock.advance(2000)
  await t.clock.settle()
  expect(t.w.handles.filter(h => !h.closed)).toHaveLength(0)
  expect(t.last()).toBe('voice off')
})

// B6 (N-c): a host close or quit send that never settles must not hold the pump. The whole stop is bounded by the 2 s
// timer: past it the turn goes on, the hooks and /voice-loop answer, and a stuck close is recorded when it settles.
const B6_ENV = { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: FAKE, VOICE_LOOP_EVENT_LOG: EVENTS }
const closes = (t: World) => t.log().filter((l: { name: string }) => l.name === 'process.close')

test('a host close that never settles: start()\'s stop ends at 2 s, then /voice-loop and session.end complete (B6)', async ($, on) => {
  let release = () => undefined as void
  const t = world(on, { env: B6_ENV, closeWait: new Promise<void>(r => { release = r }) })
  await start($, t, BENCH)
  await t.emit(0, { ev: 'ready' })
  let started = false
  void $.session.start({ cwd: BENCH, surface: 'terminal', isInteractive: true }).then(() => { started = true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  await t.clock.advance(2000)
  expect(started).toBe(true)
  expect(t.w.calls).toContain('close')
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toBe('TEST MODE · ' + HINT)
  let reply: unknown = null
  void $.command.run({ command: 'voice-loop', args: '' } as never).then(r => { reply = r })
  await t.clock.settle()
  expect(reply).toEqual({ text: 'TEST MODE · voice starting' })
  expect(t.w.opens).toHaveLength(2)
  let ended = false
  void $.session.end({ reason: 'other', sessionId: 's1' } as never).then(() => { ended = true })
  await t.clock.settle()
  await t.clock.advance(2000)
  expect(ended).toBe(true)
  expect(t.ops(1)).toEqual([{ op: 'quit' }])
  expect(t.last()).toBe('TEST MODE · voice off')
  // both closes were issued and are still stuck; each is recorded only once it settles
  expect(t.w.calls.filter(c => c === 'close')).toHaveLength(2)
  expect(closes(t)).toHaveLength(0)
  release()
  await t.clock.settle()
  expect(closes(t)).toHaveLength(2)
  expect(t.w.handles.filter(h => !h.closed)).toHaveLength(0)
})

test('a host quit send that never settles: start()\'s stop ends at 2 s with the close, then /voice-loop and session.end complete (B6)', async ($, on) => {
  const t = world(on, { env: B6_ENV, quitWait: new Promise<void>(() => undefined) })
  await start($, t, BENCH)
  await t.emit(0, { ev: 'ready' })
  let started = false
  void $.session.start({ cwd: BENCH, surface: 'terminal', isInteractive: true }).then(() => { started = true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  await t.clock.advance(2000)
  expect(started).toBe(true)
  expect(t.w.handles[0]?.closed).toBe(true)
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toBe('TEST MODE · ' + HINT)
  let reply: unknown = null
  void $.command.run({ command: 'voice-loop', args: '' } as never).then(r => { reply = r })
  await t.clock.settle()
  expect(reply).toEqual({ text: 'TEST MODE · voice starting' })
  expect(t.w.opens).toHaveLength(2)
  let ended = false
  void $.session.end({ reason: 'other', sessionId: 's1' } as never).then(() => { ended = true })
  await t.clock.settle()
  await t.clock.advance(2000)
  expect(ended).toBe(true)
  expect(t.ops(1)).toEqual([{ op: 'quit' }])
  expect(t.last()).toBe('TEST MODE · voice off')
  expect(t.w.handles.filter(h => !h.closed)).toHaveLength(0)
  expect(closes(t)).toHaveLength(2)
})

// B6, the normal path: once the helper exits, its close is awaited (within the 2 s) before the start goes on.
test('a helper that exits on quit: start()\'s stop awaits its close before the start goes on (B6)', async ($, on) => {
  let release = () => undefined as void
  const t = world(on, { env: B6_ENV, closeWait: new Promise<void>(r => { release = r }) })
  await start($, t, BENCH)
  await t.emit(0, { ev: 'ready' })
  let started = false
  void $.session.start({ cwd: BENCH, surface: 'terminal', isInteractive: true }).then(() => { started = true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  await t.exit(0)
  expect(t.w.calls).toContain('close')
  await t.clock.advance(1000)
  expect(started).toBe(false)
  expect(t.w.opens).toHaveLength(1)
  release()
  await t.clock.settle()
  expect(started).toBe(true)
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toBe('TEST MODE · ' + HINT)
  expect(closes(t)).toHaveLength(1)
})

// F-1: a helper send inside the pump that never settles (a frozen helper with its input pipe full) is bounded like the
// stop (B6): the off switch never wedges. Two turns' speaks queue behind the stuck one; the off still waits one bound.
test('a speak send that never settles: /voice-loop off and session.end complete after the 2 s bound (F-1)', async ($, on) => {
  let release = () => undefined as void
  const t = world(on, { env: B6_ENV, speakWait: new Promise<void>(r => { release = r }) })
  const names = () => t.log().map((l: { name: string }) => l.name)
  await start($, t, BENCH)
  await t.emit(0, { ev: 'ready' })
  await turn($, t, 'One.')
  await turn($, t, 'Two.')
  expect(t.ops(0).filter(op => op.op === 'speak')).toHaveLength(1)
  let reply: unknown = null
  void $.command.run({ command: 'voice-loop', args: '' } as never).then(r => { reply = r })
  await t.clock.settle()
  expect(reply).toBe(null)
  // fix-offend (authorized): the quit goes at the off's raise, before the second speak, which is then never sent
  expect(t.ops(0).at(-1)).toEqual({ op: 'quit' })
  await t.clock.advance(2000)
  expect(reply).toEqual({ text: 'TEST MODE · voice off' })
  expect(t.ops(0).map(op => op.op)).toEqual(['speak', 'quit'])
  let ended = false
  void $.session.end({ reason: 'other', sessionId: 's1' } as never).then(() => { ended = true })
  await t.clock.settle()
  await t.clock.advance(2000)
  expect(ended).toBe(true)
  expect(t.last()).toBe('TEST MODE · voice off')
  expect(names().filter(n => n === 'helper.send.timeout')).toHaveLength(1)
  expect(names()).not.toContain('helper.send.late')
  release()
  await t.clock.settle()
  expect(names()).toContain('helper.send.late')
})

// S3c (F-3, MX): the helper exits on its quit, then the close the exit chain issued hangs. The 2 s timer still ends
// the stop, with that one close and no second one.
test('a helper that exits on quit but whose close never settles: start()\'s stop still ends at 2 s (B6)', async ($, on) => {
  const t = world(on, { env: B6_ENV, closeWait: new Promise<void>(() => undefined) })
  await start($, t, BENCH)
  await t.emit(0, { ev: 'ready' })
  let started = false
  void $.session.start({ cwd: BENCH, surface: 'terminal', isInteractive: true }).then(() => { started = true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  await t.exit(0)
  expect(t.w.calls.filter(c => c === 'close')).toHaveLength(1)
  await t.clock.advance(1000)
  expect(started).toBe(false)
  await t.clock.advance(1000)
  expect(started).toBe(true)
  expect(t.w.opens).toHaveLength(1)
  expect(t.w.calls.filter(c => c === 'close')).toHaveLength(1)
})

// N2 (R4): while a non-clear session end is in flight (its helper stop not yet settled), /voice-loop on opens nothing
// and says why at once.
test('/voice-loop on while a session end is in flight: nothing opens, and the status says the session ended (N2)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  let done = false
  const ended = $.session.end({ reason: 'resume', sessionId: 's1' } as never).then(() => { done = true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  const r = await voice($, t)
  expect(done).toBe(false)
  expect(t.w.opens).toHaveLength(1)
  expect(t.last()).toBe('voice off · session ended')
  expect(r).toEqual({ text: 'voice off · session ended' })
  await t.clock.advance(2000)
  await ended
  // the refusal starts nothing later on its own
  await t.clock.advance(95000)
  expect(t.last()).toBe('voice off · session ended')
  expect(t.w.opens).toHaveLength(1)
})

// N-a: the N2 reply is the status text, never a stale file problem from an earlier load.
test('/voice-loop on while a session end that followed a file problem is in flight: the reply is the status text (N-a)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  await voice($, t)
  t.w.files['phrases.json'] = null
  expect(await voice($, t)).toEqual({ text: expect.stringContaining('phrases.json') })
  // the off's stop is still pending, so the end stays in flight
  const ended = $.session.end({ reason: 'resume', sessionId: 's1' } as never)
  await t.clock.settle()
  const r = await voice($, t)
  expect(t.last()).toBe('voice off · session ended')
  expect(r).toEqual({ text: t.last() })
  expect(t.w.opens).toHaveLength(1)
  await t.clock.advance(2000)
  await ended
})

// Roman's decision A (18 Dec): once a non-clear end (/resume) has finished, its stops settled, /voice-loop turns voice
// on again like any on.
test('/voice-loop on after a session end has finished: a helper opens, with the normal starting status (decision A)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  const ended = $.session.end({ reason: 'resume', sessionId: 's1' } as never)
  await t.clock.settle()
  await t.clock.advance(2000)
  await ended
  expect(t.w.handles[0]?.closed).toBe(true)
  expect(t.last()).toBe('voice off')
  const r = await voice($, t)
  expect(t.w.opens).toHaveLength(2)
  // G-2 (fix round 3, fail-closed): the resumed thread may drop a section added now, so the next-thread note shows
  expect(r).toEqual({ text: 'voice starting · spoken summaries may start only with the next thread (/clear)' })
  expect(t.last()).toBe('voice starting · spoken summaries may start only with the next thread (/clear)')
  await t.emit(1, { ev: 'ready' })
  expect(t.last()).toBe('voice on · spoken summaries may start only with the next thread (/clear)')
})

// G-1, G-4 (fix round 3): a start never clears another end's token. A second session.start while a non-clear end is
// in flight opens nothing, and /voice-loop still refuses until that end has finished (PR3, PR8).
test('a second session.start while a session end is in flight opens nothing, and /voice-loop refuses until the end finished (G-1, G-4)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  let aDone = false
  const A = $.session.end({ reason: 'resume', sessionId: 's1' } as never).then(() => { aDone = true })
  await t.clock.settle()
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  const before = t.w.statuses.length
  await start($, t)
  expect(aDone).toBe(false)
  expect(t.w.opens).toHaveLength(1)
  expect(t.w.statuses.slice(before).some(s => s.startsWith('voice starting'))).toBe(false)
  expect(t.last()).toBe('voice off · session ended')
  const r = await voice($, t)
  expect(r).toEqual({ text: 'voice off · session ended' })
  expect(t.w.opens).toHaveLength(1)
  await t.clock.advance(2000)
  await A
  // the positive witness: once the end has finished, /voice-loop turns voice on (decision A)
  await voice($, t)
  expect(t.w.opens).toHaveLength(2)
})

// G-2 (fix round 3, fail-closed): a thread that goes on after a non-clear end (/resume) may not send a section added
// now, so /voice-loop on says when spoken summaries start; a /clear starts a fresh thread and the note goes (PR11).
test('/voice-loop on after a finished /resume says summaries start with the next thread; after a /clear it does not (G-2)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  await $.prompt.compose(COMPOSE as never)
  const ended = $.session.end({ reason: 'resume', sessionId: 's1' } as never)
  await t.clock.settle()
  await t.clock.advance(2000)
  await ended
  expect(await voice($, t)).toEqual({ text: 'voice starting · spoken summaries may start only with the next thread (/clear)' })
  expect(t.w.opens).toHaveLength(2)
  await end($, t, 'clear')
  await $.prompt.compose(COMPOSE as never)
  await voice($, t)
  expect(await voice($, t)).toEqual({ text: 'voice starting' })
  expect(t.w.opens).toHaveLength(3)
})

// P1 (Task 10 batch): the next-thread note is cleared at a /clear, which starts a fresh thread (status only; voice goes on).
test('a /clear removes the next-thread note from the status; voice stays on (P1)', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' })
  await $.prompt.compose(COMPOSE as never)
  const ended = $.session.end({ reason: 'resume', sessionId: 's1' } as never)
  await t.clock.settle()
  await t.clock.advance(2000)
  await ended
  await voice($, t)
  await t.emit(1, { ev: 'ready' })
  expect(t.last()).toBe('voice on · spoken summaries may start only with the next thread (/clear)')
  await end($, t, 'clear')
  expect(t.last()).toBe('voice on')
  expect(t.w.opens).toHaveLength(2)
})

// I1: every code but the helper's NOT_FATAL_CODES is fatal, an unknown one too: its cause outlives the exit.
for (const code of ['no_speaker', 'load_failed', 'helper_crashed', 'a_code_from_a_newer_helper']) {
  test(`error ${code}, then the helper exits: the code is still on the status line`, async ($, on) => {
    const t = world(on)
    await start($, t)
    await t.emit(0, { ev: 'error', code, detail: 'd' })
    await t.exit(0)
    expect(t.last()).toBe(`voice stopped · ${code}: d; log: %LOCALAPPDATA%\\claude-voice-loop\\logs\\helper.log`)
  })
}

test('after the helper exits, the status never reads « listening »', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.emit(0, { ev: 'ready' }, { ev: 'state', state: 'listening' })
  expect(t.last()).toBe('listening')
  const before = t.w.statuses.length
  await t.exit(0)
  expect(t.last()).toMatch(/^voice stopped · log: /)
  await $.session.state({ status: 'idle' } as never)
  await t.clock.settle()
  expect(t.w.statuses.slice(before).some(s => s.includes('listening'))).toBe(false)
})

const HELPER_LOG = '%LOCALAPPDATA%\\claude-voice-loop\\logs\\helper.log'

test('D2-2: a process.open that rejects: voice stopped, the note says the helper did not start and why', async ($, on) => {
  const t = world(on, { openFails: true })
  await start($, t)
  expect(t.w.opens).toHaveLength(1)
  // the kit replaces a throwing hook's message with its own (HooksError); the open error's own text is pinned with
  // the fake $ below
  const last = t.last()
  expect(last.startsWith('voice stopped · helper did not start: ')).toBe(true)
  expect(last.endsWith('; log: ' + HELPER_LOG)).toBe(true)
  expect(last.length).toBeGreaterThan(('voice stopped · helper did not start: ; log: ' + HELPER_LOG).length)
})

test('D2-2: an exit read before any line: the note gives the exit error', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.piece(0, { exit: { code: null, signal: null, error: 'spawn C:/missing/python.exe ENOENT' } })
  expect(t.last()).toBe('voice stopped · helper did not start: spawn C:/missing/python.exe ENOENT; log: ' + HELPER_LOG)
})

test('D2-2: an exit before any line with no error: the note gives the first 200 characters of the last stderr piece', async ($, on) => {
  const t = world(on)
  await start($, t)
  const long = 'ModuleNotFoundError: ' + 'x'.repeat(300)
  await t.piece(0, { stream: 'stderr', text: 'Traceback (most recent call last):' })
  await t.piece(0, { stream: 'stderr', text: long })
  await t.piece(0, { exit: { code: 1, signal: null } })
  expect(t.last()).toBe(`voice stopped · helper did not start: ${long.slice(0, 200)}; log: ${HELPER_LOG}`)
})

for (const [exit, said] of [
  [{ code: 9, signal: null }, 'exit code 9'],
  [{ code: 0, signal: null }, 'exit code 0'],
  [{ code: null, signal: 'SIGKILL' }, 'signal SIGKILL'],
  [{ code: null, signal: null }, 'exit code unknown'],
] as const) {
  test(`C4-O1: an exit before any line with ${JSON.stringify(exit)}: the reason reads « ${said} »`, async ($, on) => {
    const t = world(on)
    await start($, t)
    await t.piece(0, { exit })
    expect(t.last()).toBe(`voice stopped · helper did not start: ${said}; log: ${HELPER_LOG}`)
  })
}

test('no ready within 90 s: the process is closed and the status says so', async ($, on) => {
  const t = world(on)
  await start($, t)
  await t.clock.advance(89_000)
  expect(t.ops(0)).toEqual([])
  await t.clock.advance(2_000)
  expect(t.ops(0)).toEqual([{ op: 'quit' }])
  expect(t.last()).toContain('voice did not start in 90 seconds')
  await t.clock.advance(2_000)
  expect(t.w.calls).toContain('close')
  expect(t.last()).not.toContain('listening')
})

// --- the event log -------------------------------------------------------------------------------------------

test('the event log: version line first, then events and effects with t, kind and name', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: FAKE, VOICE_LOOP_EVENT_LOG: EVENTS } })
  await start($, t, BENCH)
  await t.emit(0, { ev: 'ready' }, { ev: 'text', seq: 1, text: 'Hi.' })
  const log = t.log()
  expect(log[0]).toEqual({ kind: 'version', t: expect.any(Number), version: VERSION, base: VERSION, builtAt: 'x' })
  for (const l of log.slice(1)) {
    expect(typeof l.t).toBe('number')
    expect(['event', 'effect']).toContain(l.kind)
    expect(typeof l.name).toBe('string')
  }
  expect(log.some((l: { name: string }) => l.name === 'session.start')).toBe(true)
  expect(log).toContainEqual(expect.objectContaining({ kind: 'effect', name: 'process.open' }))
  expect(log).toContainEqual(expect.objectContaining({ kind: 'effect', name: 'prompt.fill', text: 'Hi. ' }))
})

// 15 s: the test takes 2.6-5.1 s against the kit's 5 s default; extractSpoken is about 0.16 s of it per 1.1 MB turn
// (unchanged by PD1), so the rest of the time is spent outside the scrub.
test('an event log past 2 MiB continues in a second file', { timeoutMs: 15_000 }, async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: 'off', VOICE_LOOP_EVENT_LOG: EVENTS } })
  await start($, t, BENCH)
  const big = 'word '.repeat(220_000)
  await turn($, t, `**Aloud:** ${big}`)
  expect(t.w.writes[EVENTS + '.1']).toBeUndefined()
  await turn($, t, `**Aloud:** ${big}`)
  const second = t.log(EVENTS + '.1')
  expect(second[0].kind).toBe('version')
  expect(second.some((l: { name?: string }) => l.name === 'helper.op')).toBe(true)
  expect((t.w.writes[EVENTS] as string).length).toBeLessThanOrEqual(2 * 1024 * 1024)
})

test('an event log that cannot be written is named on the status line', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: 'off', VOICE_LOOP_EVENT_LOG: EVENTS }, writeFails: true })
  await start($, t, BENCH)
  await turn($, t, '**Aloud:** Hi.')
  expect(t.last()).toContain('event log: cannot write ' + EVENTS)
})

test('S7: a helper line that carries kind, id or on fields never reaches dispatch\'s own checks', async ($, on) => {
  const t = world(on, { env: { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: FAKE, VOICE_LOOP_EVENT_LOG: EVENTS } })
  await start($, t, BENCH)
  await t.emit(0, { ev: 'ready', protocol: 1 })
  await t.emit(0, { ev: 'state', state: 'listening', kind: 'fillResult', id: 999, isFilled: true })
  await t.emit(0, { ev: 'state', state: 'hearing', kind: 'voice', on: true })
  const names = t.log().map((l: { name?: string }) => l.name)
  // positive witness: both lines were read and reduced as helper states
  expect(names.filter(n => n === 'helper.line')).toHaveLength(3)
  expect(t.last()).toBe('TEST MODE · hearing')
  expect(names).not.toContain('result.unmatched')
})

// --- fake-$ harness: prompt.edit (C7, R14), refusal causes, the submit argument ----------------------------------

type Hook = (...args: unknown[]) => Promise<unknown>
const flush = async () => {
  for (let i = 0; i < 30; i++) await new Promise(r => setTimeout(r, 0))
}
const host = () => {
  const hooks: Record<string, Hook> = {}
  const collect = (name: string, a: unknown, b?: unknown) => { hooks[name] = (typeof a === 'function' ? a : b) as Hook }
  register(collect as never)
  const h = {
    hooks,
    sent: [] as Record<string, unknown>[],
    statuses: [] as string[],
    submits: [] as unknown[],
    box: '',
    gate: null as Promise<void> | null,
    clearAnswer: null as null | { isFilled: boolean; refusal?: string },
    clearThrows: false,
    pieces: [] as unknown[],
    waiter: null as ((p: unknown) => void) | null,
    opens: [] as unknown[],
    reads: [] as string[],
  }
  const files: Record<string, string> = {
    'voice-loop.config.json': JSON.stringify(CONFIG),
    'phrases.json': JSON.stringify(PHRASES_JSON),
    'checked-version.txt': VERSION,
  }
  const $ = {
    plugin: { root: 'C:\\repo\\addon' },
    env: { get: async () => undefined },
    fs: {
      read: async (p: string) => { h.reads.push(p); return files[p.replace(/^.*[\\/]/, '')] },
      write: async () => undefined,
    },
    session: { version: async () => ({ version: VERSION, base: VERSION, builtAt: 'x' }) },
    command: { register: async () => ({ command: 'voice-loop', dispose: async () => undefined }) },
    ui: { status: (text: string) => { h.statuses.push(text) } },
    clock: { now: async () => 0, every: () => ({ cancel: () => undefined }) },
    process: {
      open: async (a: unknown) => { h.opens.push(a); return { token: 'T1', pid: 1 } },
      read: () => (h.pieces.length > 0 ? Promise.resolve(h.pieces.shift()) : new Promise(r => { h.waiter = r })),
      send: async (a: { text: string }) => { h.sent.push(JSON.parse(a.text)) },
      close: async () => undefined,
    },
    prompt: {
      read: async () => ({ text: h.box, cursor: h.box.length }),
      fill: async (a: { text: string; mode: string }) => {
        if (h.gate) await h.gate
        if (a.mode === 'replace' && h.clearThrows) throw new Error('fill rejected')
        if (a.mode === 'replace' && h.clearAnswer) return { ...h.clearAnswer, text: h.box, cursor: 0 }
        h.box = a.mode === 'append' ? h.box + a.text : a.text
        return { isFilled: true, text: h.box, cursor: h.box.length }
      },
      submit: async (a: unknown) => { h.submits.push(a); return { text: '' } },
    },
  }
  const line = async (l: unknown) => {
    const piece = { stream: 'stdout', text: JSON.stringify(l) + '\n' }
    if (h.waiter) {
      const f = h.waiter
      h.waiter = null
      f(piece)
    } else {
      h.pieces.push(piece)
    }
    await flush()
  }
  const begin = async () => {
    await hooks['session.start']($, { cwd: 'C:\\x', surface: 'terminal', isInteractive: true }, async (e: unknown) => e)
    await flush()
    // voice starts only with /voice-loop
    await hooks['command.run']($, { command: 'voice-loop', args: '' })
    await flush()
    await line({ ev: 'ready' })
  }
  return { h, $, line, begin }
}
const EDIT = { origin: { kind: 'composer' }, text: 'ab', cursor: 2, start: 2, end: 2, inputText: 'c' }

test('prompt.edit passes on unchanged and stops a speak not yet answered (direct call, C7)', async () => {
  const { h, $, line, begin } = host()
  await begin()
  await h.hooks['turn.complete']($, { answer: '**Aloud:** Hello.', reason: 'answer', isAborted: false, turnId: 't', durationMs: 1 },
    async () => ({ text: '' }))
  await flush()
  expect(h.sent).toEqual([{ op: 'speak', id: 's1', text: 'Hello.', reply: true }])
  const answer = { text: 'abc', cursor: 3 }
  const got = await onPromptEdit($ as never, EDIT as never, (async () => answer) as never)
  expect(got).toBe(answer)
  await flush()
  expect(h.sent).toEqual([{ op: 'speak', id: 's1', text: 'Hello.', reply: true }, { op: 'stop' }])
  // answered: a key no longer stops anything
  await line({ ev: 'spoke', id: 's1', ok: true })
  await onPromptEdit($ as never, EDIT as never, (async () => answer) as never)
  await flush()
  expect(h.sent).toHaveLength(2)
  // the helper says it speaks on its own (a repeat): a key stops it
  await line({ ev: 'state', state: 'speaking' })
  await onPromptEdit($ as never, EDIT as never, (async () => answer) as never)
  await flush()
  expect(h.sent).toEqual([{ op: 'speak', id: 's1', text: 'Hello.', reply: true }, { op: 'stop' }, { op: 'stop' }])
})

test('an edit raised while the add-on\'s own fill is pending is ignored (R14)', async () => {
  const { h, $, line, begin } = host()
  await begin()
  await line({ ev: 'state', state: 'speaking' })
  let release = () => undefined as void
  h.gate = new Promise<void>(r => { release = r })
  await line({ ev: 'text', seq: 1, text: 'Typed meanwhile.' })
  const answer = { text: 'x', cursor: 1 }
  expect(await onPromptEdit($ as never, EDIT as never, (async () => answer) as never)).toBe(answer)
  await flush()
  expect(h.sent).toEqual([])
  h.gate = null
  release()
  await flush()
  expect(h.box).toBe('Typed meanwhile. ')
  await onPromptEdit($ as never, EDIT as never, (async () => answer) as never)
  await flush()
  expect(h.sent).toEqual([{ op: 'stop' }])
})

test('the helper runs in the parent of $.plugin.root, with the config and phrases read from there', async () => {
  const { h, begin } = host()
  await begin()
  expect(h.opens).toEqual([{ argv: [PY, '-E', '-s', '-u', '-m', 'helper.main', '--config', 'C:\\repo\\voice-loop.config.json'],
    cwd: 'C:\\repo', env: { PYTHONIOENCODING: 'utf-8' } }])
  // the start reads three files; /voice-loop (begin's way to voice on) reads the two Roman writes again
  expect(h.reads).toEqual(['C:\\repo\\voice-loop.config.json', 'C:\\repo\\phrases.json', 'C:\\repo\\checked-version.txt',
    'C:\\repo\\voice-loop.config.json', 'C:\\repo\\phrases.json'])
})

test('the submit argument is exactly { text, asUser: true }: no wait, no other field', async () => {
  const { h, line, begin } = host()
  await begin()
  await line({ ev: 'text', seq: 1, text: 'Create a file.' })
  await line({ ev: 'cmd', seq: 2, name: 'send' })
  expect(h.submits).toHaveLength(1)
  expect(h.submits[0]).toStrictEqual({ text: 'Create a file.', asUser: true })
})

test('a clear refused with a cause: the cause reaches the reducer (dialog)', async () => {
  const { h, line, begin } = host()
  await begin()
  await line({ ev: 'text', seq: 1, text: 'Create a file.' })
  h.clearAnswer = { isFilled: false, refusal: 'dialog' }
  await line({ ev: 'cmd', seq: 2, name: 'send' })
  expect(h.submits).toEqual([])
  expect(h.statuses[h.statuses.length - 1]).toBe('voice on · not sent: a dialog is open, the text is still in the box')
})

// S4: the send clear's result joins the pump, so a status raised while the clear is in flight is reduced first.
test('S4: a dialog raised while the send clear is in flight: no submit; the text returns when the box does', async () => {
  const { h, $, line, begin } = host()
  await begin()
  await line({ ev: 'text', seq: 1, text: 'Create a file.' })
  let release = () => undefined as void
  h.gate = new Promise<void>(r => { release = r })
  await line({ ev: 'cmd', seq: 2, name: 'send' })
  await h.hooks['session.state']($, { status: 'waiting', waitingFor: 'input needed' }, async (e: unknown) => e)
  await flush()
  // positive witness: the clear is still held at the gate
  expect(h.box).toBe('Create a file. ')
  h.gate = null
  release()
  await flush()
  expect(h.box).toBe('')
  expect(h.submits).toEqual([])
  expect(h.sent).toContainEqual({ op: 'tone', name: 'nothing' })
  expect(h.sent).not.toContainEqual({ op: 'tone', name: 'sent' })
  expect(h.statuses.at(-1)).toBe('voice on · 1 unsent text kept · not sent: a dialog opened; the text returns to the box when it closes')
  await h.hooks['session.state']($, { status: 'idle' }, async (e: unknown) => e)
  await flush()
  expect(h.box).toBe('Create a file. ')
  expect(h.submits).toEqual([])
})

// S3: a key typed after « send it »'s read is never wiped: the box is read again just before the clear.
test('S3: a box that changed after the send read: no clear, no submit, the typed key kept, the status says why', async () => {
  const { h, $, line, begin } = host()
  await begin()
  await line({ ev: 'text', seq: 1, text: 'Create a file.' })
  const read0 = $.prompt.read
  let armed = true
  $.prompt.read = async () => {
    const r = await read0()
    if (armed) { h.box += 'x'; armed = false }
    return r
  }
  const fills: string[] = []
  const fill0 = $.prompt.fill
  $.prompt.fill = async (a: { text: string; mode: string }) => { fills.push(a.mode); return fill0(a) }
  await line({ ev: 'cmd', seq: 2, name: 'send' })
  expect(fills).toEqual([])
  expect(h.submits).toEqual([])
  expect(h.box).toBe('Create a file. x')
  expect(h.sent).toContainEqual({ op: 'tone', name: 'nothing' })
  expect(h.statuses.at(-1)).toBe('voice on · not sent: the box changed; send again or press Enter')
  // positive witness: the next « send it » on the unchanged box sends it, the typed key included
  await line({ ev: 'cmd', seq: 3, name: 'send' })
  expect(fills).toEqual(['replace'])
  expect(h.submits).toEqual([{ text: 'Create a file. x', asUser: true }])
})

test('S3: the second read is compared to the character: a new line typed after the send read also stops the send', async () => {
  const { h, $, line, begin } = host()
  await begin()
  await line({ ev: 'text', seq: 1, text: 'Create a file.' })
  const read0 = $.prompt.read
  let armed = true
  $.prompt.read = async () => {
    const r = await read0()
    if (armed) { h.box += '\n'; armed = false }
    return r
  }
  await line({ ev: 'cmd', seq: 2, name: 'send' })
  expect(h.submits).toEqual([])
  expect(h.box).toBe('Create a file. \n')
  expect(h.statuses.at(-1)).toBe('voice on · not sent: the box changed; send again or press Enter')
})

test('S3: a read that fails just before the send clear counts as changed: no clear, no submit (fail-closed)', async () => {
  const { h, $, line, begin } = host()
  await begin()
  await line({ ev: 'text', seq: 1, text: 'Create a file.' })
  const read0 = $.prompt.read
  let n = 0
  $.prompt.read = async () => {
    if (++n === 2) throw new Error('read failed')
    return read0()
  }
  await line({ ev: 'cmd', seq: 2, name: 'send' })
  expect(n).toBeGreaterThanOrEqual(2)
  expect(h.submits).toEqual([])
  expect(h.box).toBe('Create a file. ')
  expect(h.statuses.at(-1)).toBe('voice on · not sent: the box changed; send again or press Enter')
})

// m2: the kit skips a throwing test hook, so a stop that rejects needs the fake $.
test('a helper stop that throws never blocks this or a later session end', async () => {
  const { h, $, begin } = host()
  await begin()
  $.clock.every = () => { throw new Error('no timer') }
  const passed = async () => 'passed'
  const end = h.hooks['session.end'] as Hook
  await expect(end($, { reason: 'other', sessionId: 's1' }, passed)).resolves.toBe('passed')
  await expect(end($, { reason: 'other', sessionId: 's1' }, passed)).resolves.toBe('passed')
  expect(h.sent).toEqual([{ op: 'quit' }])
})

// m2 with B6: the quit's exit-then-close chain starts before the timer is armed, so a throwing timer still closes the
// helper once it exits.
test('a timer call that throws: the helper is still closed once it exits after the quit (m2, B6)', async () => {
  const { h, $, begin } = host()
  await begin()
  let closes = 0
  $.process.close = async () => { closes++; return undefined }
  $.clock.every = () => { throw new Error('no timer') }
  const end = h.hooks['session.end'] as Hook
  await expect(end($, { reason: 'other', sessionId: 's1' }, async () => 'passed')).resolves.toBe('passed')
  expect(h.sent).toEqual([{ op: 'quit' }])
  expect(closes).toBe(0)
  const f = h.waiter
  h.waiter = null
  f?.({ exit: { code: 0, signal: null } })
  await flush()
  expect(closes).toBe(1)
})

// D2-2 (the kit hides a throwing hook's message): the open error's own text, cut to 200 characters, is the reason.
test('D2-2: a process.open that rejects: the note carries its error, cut to 200 characters, and the log path', async () => {
  const { h, $, begin } = host()
  const err = 'spawn C:/missing/python.exe ENOENT ' + 'y'.repeat(300)
  $.process.open = async () => { throw new Error(err) }
  await begin()
  const last = h.statuses.at(-1) as string
  expect(last.startsWith(`voice stopped · helper did not start: ${('Error: ' + err).slice(0, 200)}; log: `)).toBe(true)
  expect(last).toMatch(/; log: [^;]*helper\.log$/)
})

// R4 with decision A: a session end raised while a start is still loading its files, and finished before that start
// reaches its turn, still wins. Only /voice-loop is unlocked by a finished end, never a start already under way.
test('a session end raised and finished while a later start loads its files: that start opens no helper (R4)', async () => {
  const { h, $, begin } = host()
  await begin()
  expect(h.opens).toHaveLength(1)
  let release = () => undefined as void
  const gate = new Promise<void>(r => { release = r })
  const read = $.fs.read
  $.fs.read = async (p: string) => { await gate; return read(p) }
  const again = h.hooks['session.start']($, { cwd: 'C:\\x', surface: 'terminal', isInteractive: true }, async (e: unknown) => e)
  await flush()
  const ending = h.hooks['session.end']($, { reason: 'resume', sessionId: 's1' }, async () => 'passed')
  await flush()
  expect(h.sent).toEqual([{ op: 'quit' }])
  const f = h.waiter
  h.waiter = null
  f?.({ exit: { code: 0, signal: null } })
  await ending
  release()
  await again
  await flush()
  expect(h.opens).toHaveLength(1)
  // the positive witness: the command still turns voice on after the finished end (decision A)
  await h.hooks['command.run']($, { command: 'voice-loop', args: '' })
  await flush()
  expect(h.opens).toHaveLength(2)
})

// The fake helper exits now (its read answers the exit piece).
const exitNow = (h: { waiter: ((p: unknown) => void) | null }) => {
  const f = h.waiter
  h.waiter = null
  f?.({ exit: { code: 0, signal: null } })
}

// G-1 (fix round 3): one token per session.end, and each end removes only its own. End A finishes while end B is still
// in flight (its turn waits behind a busy pump): /voice-loop stays refused until B has finished.
test('an end that finishes removes only its own token: a later end still in flight keeps /voice-loop closed (G-1)', async () => {
  const { h, $, begin } = host()
  await begin()
  const A = h.hooks['session.end']($, { reason: 'resume', sessionId: 's1' }, async () => 'passed')
  await flush()
  expect(h.sent).toEqual([{ op: 'quit' }])
  // the pump is held: a session.state turn waits on the box read
  let release = () => undefined as void
  const gate = new Promise<void>(r => { release = r })
  const read = $.prompt.read
  $.prompt.read = async () => { await gate; return read() }
  void h.hooks['session.state']($, { status: 'idle' }, async (e: unknown) => e)
  await flush()
  const cmd = h.hooks['command.run']($, { command: 'voice-loop', args: '' })
  const B = h.hooks['session.end']($, { reason: 'other', sessionId: 's1' }, async () => 'passed')
  await flush()
  exitNow(h)
  await A
  release()
  expect(await cmd).toEqual({ text: 'voice off · session ended' })
  await B
  await flush()
  expect(h.opens).toHaveLength(1)
  // the positive witness: with no end in flight, /voice-loop turns voice on (decision A)
  await h.hooks['command.run']($, { command: 'voice-loop', args: '' })
  await flush()
  expect(h.opens).toHaveLength(2)
})

// G-3 (fix round 3): a start that gives way to an end raised since it began replaces no voice state and registers
// nothing (its config is already written, N-2), so the helper /voice-loop opened after that end finished (decision A)
// stays, and the status stays true (PR9).
test('a start that gives way leaves the helper /voice-loop opened after the end, with a true status (G-3)', async () => {
  const { h, $, begin, line } = host()
  await begin()
  let gateOn = true
  let release = () => undefined as void
  const gate = new Promise<void>(r => { release = r })
  const read = $.fs.read
  $.fs.read = async (p: string) => { if (gateOn) await gate; return read(p) }
  const again = h.hooks['session.start']($, { cwd: 'C:\\x', surface: 'terminal', isInteractive: true }, async (e: unknown) => e)
  await flush()
  gateOn = false
  const ending = h.hooks['session.end']($, { reason: 'resume', sessionId: 's1' }, async () => 'passed')
  await flush()
  exitNow(h)
  await ending
  await h.hooks['command.run']($, { command: 'voice-loop', args: '' })
  await flush()
  await line({ ev: 'ready' })
  expect(h.opens).toHaveLength(2)
  release()
  await flush()
  expect(h.sent.filter(op => op.op === 'quit')).toHaveLength(1)
  expect(h.statuses.at(-1)).toMatch(/^voice on/)
  await again
  expect(h.opens).toHaveLength(2)
})

// G-8 (fix round 3): an end that comes while /voice-loop on loads its files wins: nothing opens, « voice starting »
// never shows, and the reply is the status (N-a) (PR5).
test('a session end raised while /voice-loop on loads its files: nothing opens, never « voice starting » (G-8)', async () => {
  const { h, $, begin } = host()
  await begin()
  expect(await h.hooks['command.run']($, { command: 'voice-loop', args: '' })).toEqual({ text: 'voice off' })
  exitNow(h)
  await flush()
  let release = () => undefined as void
  const gate = new Promise<void>(r => { release = r })
  const read = $.fs.read
  $.fs.read = async (p: string) => { await gate; return read(p) }
  const before = h.statuses.length
  const cmd = h.hooks['command.run']($, { command: 'voice-loop', args: '' })
  await flush()
  const ending = h.hooks['session.end']($, { reason: 'resume', sessionId: 's1' }, async () => 'passed')
  await flush()
  release()
  expect(await cmd).toEqual({ text: 'voice off · session ended' })
  await ending
  await flush()
  expect(h.opens).toHaveLength(1)
  expect(h.statuses.slice(before).some(s => s.startsWith('voice starting'))).toBe(false)
})

// The fake $ in test mode, so record() writes the event log, with timers held to be fired by hand.
const testHost = () => {
  const x = host()
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const $ = x.$ as any
  const env: Record<string, string> = { VOICE_LOOP_TEST: '1', VOICE_LOOP_HELPER: FAKE, VOICE_LOOP_EVENT_LOG: EVENTS }
  $.env.get = async (k: string) => env[k]
  let text = ''
  $.fs.write = async (_p: string, t: string) => { text = t }
  const timers: { ms: number; fn: () => void; cancelled: boolean }[] = []
  $.clock.every = (ms: number, fn: () => void) => {
    const timer = { ms, fn, cancelled: false }
    timers.push(timer)
    return { cancel: () => { timer.cancelled = true } }
  }
  const names = (): string[] => text.split('\n').filter(l => l !== '').map(l => JSON.parse(l).name)
  const begin = async () => {
    await x.h.hooks['session.start']($, { cwd: BENCH, surface: 'terminal', isInteractive: true }, async (e: unknown) => e)
    await flush()
    // voice starts only with /voice-loop
    await x.h.hooks['command.run']($, { command: 'voice-loop', args: '' })
    await flush()
    await x.line({ ev: 'ready' })
  }
  const exit = async () => {
    const f = x.h.waiter
    x.h.waiter = null
    f?.({ exit: { code: 0, signal: null } })
    await flush()
  }
  const end = () => x.h.hooks['session.end']($, { reason: 'other', sessionId: 's1' }, async () => 'passed')
  return { h: x.h, $, timers, names, begin, exit, end }
}

// Close after exit (seen live on every normal stop): the exit ended the token (d.ts: « The exit … ends the token »),
// so the host refuses the close that follows. That answer is recorded as expected, not as an error.
test('the host\'s refusal of a close after the helper exited is recorded as expected, not as an error', async () => {
  const x = testHost()
  await x.begin()
  x.$.process.close = async () => {
    throw new Error('HooksError: voice-loop: process.close: takes a token this hooks module holds open (host check)')
  }
  const ending = x.end()
  await flush()
  expect(x.h.sent).toEqual([{ op: 'quit' }])
  await x.exit()
  await ending
  expect(x.names()).toContain('process.close.released')
  expect(x.names()).not.toContain('process.close.error')
  expect(x.names().at(-1)).toBe('process.close')
})

// S7 (F-3, MR): a close that rejects after the 2 s bound, on a helper that never exited, is an error, recorded late.
test('a close issued at the 2 s bound that rejects later: process.close.error, then process.close (B6)', async () => {
  const x = testHost()
  await x.begin()
  let reject = (_e: Error) => undefined as void
  x.$.process.close = () => new Promise<void>((_r, rej) => { reject = rej })
  const ending = x.end()
  await flush()
  expect(x.h.sent).toEqual([{ op: 'quit' }])
  const stopTimer = x.timers.filter(t => t.ms === 2000).at(-1)
  stopTimer?.fn()
  await ending
  expect(x.names()).not.toContain('process.close')
  reject(new Error('close failed late'))
  await flush()
  expect(x.names().slice(-2)).toEqual(['process.close.error', 'process.close'])
})

// F-1: a helper send that settles in time cancels its 2 s bound (a repeating timer left armed would tick for ever).
test('a speak send that settles at once cancels its 2 s bound (F-1)', async () => {
  const x = testHost()
  await x.begin()
  await x.h.hooks['turn.complete'](x.$, { answer: '**Aloud:** Hello.', reason: 'answer', isAborted: false, turnId: 't', durationMs: 1 },
    async () => ({ text: '' }))
  await flush()
  expect(x.h.sent).toEqual([{ op: 'speak', id: 's1', text: 'Hello.', reply: true }])
  const bound = x.timers.filter(t => t.ms === 2000)
  expect(bound).toHaveLength(1)
  expect(bound[0].cancelled).toBe(true)
  expect(x.names()).not.toContain('helper.send.timeout')
})

// F-1 with m2: a timer call that throws never holds the pump on a send that never settles.
test('a speak send that never settles while the timer call throws: the turn still ends, and the next speak goes out (F-1)', async () => {
  const x = testHost()
  await x.begin()
  x.$.process.send = (a: { text: string }) => { x.h.sent.push(JSON.parse(a.text)); return new Promise<void>(() => undefined) }
  x.$.clock.every = () => { throw new Error('no timer') }
  const answer = async (text: string) => {
    await x.h.hooks['turn.complete'](x.$, { answer: `**Aloud:** ${text}`, reason: 'answer', isAborted: false, turnId: 't', durationMs: 1 },
      async () => ({ text: '' }))
    await flush()
  }
  await answer('One.')
  await answer('Two.')
  expect(x.h.sent.map(op => op.text)).toEqual(['One.', 'Two.'])
  expect(x.names()).toContain('clock.error')
})

// Item 6, fail-closed: a read that fails is not the host's release, so a refused close after it stays an error.
test('a read that fails, then a refused close: process.close.error, never process.close.released', async () => {
  const x = testHost()
  let failRead = (_e: Error) => undefined as void
  x.$.process.read = () => new Promise((resolve, reject) => {
    x.h.waiter = resolve
    failRead = reject
  })
  await x.begin()
  x.$.process.close = async () => { throw new Error('takes a token this hooks module holds open (host check)') }
  const ending = x.end()
  await flush()
  expect(x.h.sent).toEqual([{ op: 'quit' }])
  failRead(new Error('stream failed'))
  await flush()
  await ending
  expect(x.names()).toContain('process.close.error')
  expect(x.names()).not.toContain('process.close.released')
})

// S6 (F-3, MC): a stop that ends on the exit path cancels its own 2 s timer.
test('a helper that exits on its quit: the stop\'s 2 s timer is cancelled', async () => {
  const x = testHost()
  await x.begin()
  const ending = x.end()
  await flush()
  const stopTimer = x.timers.filter(t => t.ms === 2000).at(-1)
  expect(stopTimer?.cancelled).toBe(false)
  await x.exit()
  await ending
  expect(x.names()).toContain('process.close')
  expect(stopTimer?.cancelled).toBe(true)
})

// I5: every clearBox gives exactly one result, a call that throws included: no submit, the text stays, and the next
// heard line still appends (a thrown clear that left no result would wedge the queue).
test('a clear that throws on « send it »: no submit, the text still in the box, « not sent », the next line appends', async () => {
  const { h, line, begin } = host()
  await begin()
  await line({ ev: 'text', seq: 1, text: 'Create a file.' })
  h.clearThrows = true
  await line({ ev: 'cmd', seq: 2, name: 'send' })
  expect(h.submits).toEqual([])
  expect(h.box).toBe('Create a file. ')
  expect(h.statuses[h.statuses.length - 1]).toMatch(/^voice on · not sent: /)
  h.clearThrows = false
  await line({ ev: 'text', seq: 3, text: 'More.' })
  expect(h.box).toBe('Create a file. More. ')
})

// G-9 (F-1): once a send that passed its bound settles, the helper is no longer stuck: the next speak is bounded again.
test('a speak send that settles after its 2 s bound: the next speak gets a fresh bound (F-1)', async () => {
  const x = testHost()
  await x.begin()
  let release = () => undefined as void
  const held = new Promise<void>(r => { release = r })
  let first = true
  x.$.process.send = (a: { text: string }) => {
    x.h.sent.push(JSON.parse(a.text))
    if (!first) return Promise.resolve()
    first = false
    return held
  }
  const answer = async (text: string) => {
    await x.h.hooks['turn.complete'](x.$, { answer: `**Aloud:** ${text}`, reason: 'answer', isAborted: false, turnId: 't', durationMs: 1 },
      async () => ({ text: '' }))
    await flush()
  }
  const bounds = () => x.timers.filter(t => t.ms === 2000)
  await answer('One.')
  expect(bounds()).toHaveLength(1)
  bounds()[0].fn()
  await flush()
  release()
  await flush()
  expect(x.names()).toContain('helper.send.late')
  await answer('Two.')
  expect(x.h.sent.map(op => op.text)).toEqual(['One.', 'Two.'])
  expect(bounds()).toHaveLength(2)
  expect(bounds()[1].cancelled).toBe(true)
})

// G-9 (item 6): `released` is read when the close is issued, so a close issued while the token was open and refused
// later, after the exit came, stays an error.
test('a close issued at the 2 s bound, then the exit, then the close refused: process.close.error (item 6)', async () => {
  const x = testHost()
  await x.begin()
  let reject = (_e: Error) => undefined as void
  x.$.process.close = () => new Promise<void>((_r, rej) => { reject = rej })
  const ending = x.end()
  await flush()
  expect(x.h.sent).toEqual([{ op: 'quit' }])
  x.timers.filter(t => t.ms === 2000).at(-1)?.fn()
  await ending
  await x.exit()
  reject(new Error('takes a token this hooks module holds open (host check)'))
  await flush()
  expect(x.names()).toContain('process.close.error')
  expect(x.names()).not.toContain('process.close.released')
})
