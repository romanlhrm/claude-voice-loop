import type { Register } from 'claude-code'
import { initial, live, reduce, statusText, voiceSection, PASTE_FORMS } from './core'
import type { Cfg, Effect, Event, HelperLine, HelperOp, VoiceState } from './core'

// Task 8: the wiring. core.ts decides; this file reads the helper, the prompt box and the session, feeds the reducer
// one event at a time, and performs its effects in order (D11, D14, D15, D18, D20 as ruled on 19 Dec:
// voice starts only with /voice-loop; invariant clauses 3, 6, 7).
//
// One pump: every event (helper line, session state, turn end, key, /voice, tick, submit result) but a non-clear
// session end goes through one promise chain, so no two reduce from the same state. A non-clear session end reads no
// box: it is reduced in its own hook, at once, and a turn in flight then finds its box effects abandoned (clause 6,
// the cut rule at the session.end hook). Inside its turn, an event reads the box, is reduced, and its
// effects run in order; an append's or a « scratch that » clear's result is awaited and reduced at once, before
// anything queued behind it. A « send it » clear is awaited, but its result joins the queue (S4), so a status raised
// while it was in flight is reduced first; the read loop queues its next line only after that result. A submit is
// not awaited: its result joins the queue when it settles, and the read loop goes on.
//
// `$` cannot be stored (validate rule): every function that needs it takes it as its first argument.

const TEST_ROOT = 'c:\\dev\\claude-voice-loop-bench\\'
const SECTION_ID = 'voice-loop:spoken'
const LOG_PART_BYTES = 2 * 1024 * 1024
const QUIT_WAIT_MS = 2000
const TICK_MS = 1000
const DEFAULT_LOG_DIR = '%LOCALAPPDATA%/claude-voice-loop/logs'
const NEXT_THREAD = 'spoken summaries may start only with the next thread (/clear)'
const START_HINT = '/voice-loop turns voice on'
const REFUSED_NOTE = '/voice-loop could not be registered: voice stays off (see the log)'

// D2-2: `line` once a stdout line came; `stderr` is the last stderr piece only, its first 200 characters, in memory.
type Handle = { token: unknown; exited: boolean; onExit: (() => void)[]; stuck?: boolean; released?: boolean; line?: boolean; stderr?: string }
type Setup = {
  root: string
  cwd: string
  testMode: boolean
  helper: 'real' | 'off'
  replacement: string | undefined
  audioDir: string | undefined
  eventLog: string | null
}
type Filled = { isFilled: boolean; refusal?: string }

// Module state: rebuilt by register(), so a reload (or a test's own copy) starts clean.
let st: VoiceState | null = null
let cfg: Cfg = { voiceSubmit: false, phrases: [], logPath: '', pasteForms: PASTE_FORMS }
let setup: Setup | null = null
let argv: string[] | null = null
let problem: string | null = null
let current: Handle | null = null
let pump: Promise<void> = Promise.resolve()
let fills = 0
let ticker: { cancel: () => void } | null = null
let stops: Promise<void>[] = []
// An off typed but not reduced yet (its helper is already quit): show() says voice off until its turn has reduced it.
let offing = 0
let threadSection: boolean | null = null
let lostTexts = 0
// SC2 (clause 3): `waiting` statuses counted from their hook's entry (before `next(e)` settles) until their turn has
// reduced them.
let waitsPending = 0
// G-1: one id per non-clear session end, held from its hook's entry until its own stops settled. Only that end removes
// its id; nothing else does (a new module starts empty).
// Clause 6, the cut rule: `lastCut` counts the cuts, each non-clear session end and each voice off, taken at its hook's
// or command's entry, before any await, whatever the pump is doing and whether voice is set up yet (an end's id is its
// cut). Every voice start carries the count it saw when it was asked for (`since`), and opens or keeps a helper only
// while the count has not moved (S1, S2).
let endTokens = new Set<number>()
let lastCut = 0
let log = { lines: [] as string[], bytes: 0, part: 0, head: '', writing: Promise.resolve() as Promise<unknown>, error: null as string | null }

const reset = () => {
  st = null
  cfg = { voiceSubmit: false, phrases: [], logPath: '', pasteForms: PASTE_FORMS }
  setup = null
  argv = null
  problem = null
  current = null
  pump = Promise.resolve()
  fills = 0
  ticker = null
  stops = []
  offing = 0
  threadSection = null
  lostTexts = 0
  waitsPending = 0
  endTokens = new Set<number>()
  lastCut = 0
  log ={ lines: [], bytes: 0, part: 0, head: '', writing: Promise.resolve(), error: null }
}

// The one definition of « a session end is in flight » (R4, decision A): the end-token set is read only here.
const endInFlight = (): boolean => endTokens.size > 0

const slashes = (p: string): string => p.replace(/\//g, '\\').replace(/\\+$/, '')
const parent = (p: string): string => slashes(p).replace(/\\[^\\]*$/, '')
const join = (...parts: string[]): string => parts.map(slashes).join('\\')

// D14: a folder strictly inside the test root, with no `..` that could lead out of it.
const underRoot = (p: string | undefined | null): boolean =>
  !!p && !/(^|[\\/])\.\.([\\/]|$)/.test(p) && (slashes(p) + '\\').toLowerCase().startsWith(TEST_ROOT) &&
  slashes(p).length + 1 > TEST_ROOT.length

const utf8Bytes = (s: string): number => {
  let n = 0
  for (const ch of s) {
    const c = ch.codePointAt(0) as number
    n += c < 0x80 ? 1 : c < 0x800 ? 2 : c < 0x10000 ? 3 : 4
  }
  return n
}

// The test-mode event log (schema in docs/api-check.md, « Event log schema (C6) »). $.fs has no append: the current
// part is kept in memory and rewritten whole; past 2 MiB a new part starts (`.1`, `.2`), its first line the version
// line again. A failed write is shown on the status line, never swallowed.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const record = ($: any, kind: 'event' | 'effect' | 'version', name: string, fields: Record<string, unknown> = {}) => {
  if (!setup?.eventLog) return
  const line = kind === 'version' ? JSON.stringify({ kind, t: Date.now(), ...fields }) : JSON.stringify({ t: Date.now(), kind, name, ...fields })
  if (kind === 'version') log.head = line
  const size = utf8Bytes(line) + 1
  if (log.lines.length > 1 && log.bytes + size > LOG_PART_BYTES) {
    log.part++
    log.lines = log.head ? [log.head] : []
    log.bytes = log.head ? utf8Bytes(log.head) + 1 : 0
  }
  log.lines.push(line)
  log.bytes += size
  const path = log.part === 0 ? setup.eventLog : `${setup.eventLog}.${log.part}`
  const text = log.lines.join('\n') + '\n'
  log.writing = log.writing.then(() => $.fs.write(path, text)).then(
    () => undefined,
    () => {
      if (log.error === null) {
        log.error = `event log: cannot write ${path}`
        show($)
      }
    },
  )
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const show = ($: any) => {
  if (!st) return
  // Kept apart from the reducer's note, so it never hides a fatal cause (I1) through the exit.
  const lost = lostTexts > 0 ? ` · ${lostTexts} heard text${lostTexts > 1 ? 's' : ''} dropped: its helper was stopped` : ''
  // REVD-22: no repaint by a turn in flight says « on » or « listening » over a helper the off already quit
  const s = offing > 0 ? { ...st, voice: 'off' as const, speakingId: null, helperState: null, micError: null, note: null } : st
  $.ui.status(statusText(s) + lost + (log.error ? ` · ${log.error}` : ''))
}

// The one queue. A failure inside a turn is logged and the queue goes on.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const run = ($: any, fn: () => Promise<void>): Promise<void> => {
  pump = pump.then(fn).catch(err => record($, 'event', 'error', { error: String(err) }))
  return pump
}

const pendingId = (s: VoiceState, id: number): boolean =>
  s.appending.some(a => a.id === id) || s.clearing?.id === id || s.scratching === id || s.sending.some(x => x.id === id)

// `since`: for a voice start, the cut count when it was asked for. Required: a voice start without one, or after a cut
// raised since, opens nothing (fail-closed). Every other event ignores it.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const dispatch = async ($: any, ev: Event, since?: number): Promise<void> => {
  if (!st) return
  const box = String((await $.prompt.read())?.text ?? '')
  // R4, G-8: a voice start that meets a session end in flight, or a cut raised since it was asked for, opens nothing.
  // Checked after the last wait before the reduce, so an end raised during a start's or an on's earlier waits can
  // never show « voice starting ». Tokens say « an end is running now », `since` says « a cut was raised since ».
  if ('kind' in ev && ev.kind === 'voice' && ev.on && (endInFlight() || since !== lastCut)) return sayEnded($)
  if ('kind' in ev && (ev.kind === 'fillResult' || ev.kind === 'clearResult' || ev.kind === 'submitResult') && !pendingId(st, ev.id)) {
    record($, 'event', 'result.unmatched', { result: ev })
  }
  // R3: the dropped-text count belongs to one stop; a voice start begins a new count.
  if ('kind' in ev && ev.kind === 'voice' && ev.on) lostTexts = 0
  // SC2 (clause 3): a dialog whose hook was entered while this turn waited (counted
  // from that entry, before its `next(e)` settles) is known before a send's submit is decided, even
  // if its own turn is still queued behind this one: the text is kept, never submitted into it.
  if ('kind' in ev && ev.kind === 'clearResult' && ev.purpose === 'send' && waitsPending > 0 && !st.dialogOpen) {
    st = reduce(st, { kind: 'session', status: 'waiting', waitingFor: null }, box, cfg).state
  }
  const out = reduce(st, ev, box, cfg)
  st = out.state
  show($)
  for (const fx of out.effects) {
    await perform($, fx, box, since)
  }
  keepTicker($)
}

// The one way a voice start enters dispatch: its `since` is required here (clause 6).
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const dispatchOn = async ($: any, since: number): Promise<void> =>
  dispatch($, { kind: 'voice', on: true, now: await $.clock.now(), helper: setup?.helper ?? 'real' }, since)

// Clause 6 with clause 1: a box effect (append, clear, submit) is issued only while its id is still pending. A
// non-clear session end reduced in its hook while this turn waited forgot every pending id, so nothing is written to
// the box or sent after it (what was already handed to the host can still land: README L8).
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const stillPending = ($: any, id: number): boolean => {
  if (st && pendingId(st, id)) return true
  record($, 'event', 'effect.abandoned', { id })
  return false
}

// S3: the send's second read. One that fails is null, so it never equals a box.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const readBox = async ($: any): Promise<string | null> => {
  try {
    return String((await $.prompt.read())?.text ?? '')
  } catch (err) {
    record($, 'event', 'prompt.read.error', { error: String(err) })
    return null
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const fill = async ($: any, text: string, mode: 'append' | 'replace'): Promise<Filled> => {
  fills++
  try {
    const r = await $.prompt.fill({ text, mode })
    return { isFilled: r?.isFilled === true, refusal: typeof r?.refusal === 'string' ? r.refusal : undefined }
  } catch (err) {
    record($, 'event', 'prompt.fill.error', { error: String(err) })
    return { isFilled: false }
  } finally {
    fills--
  }
}

// D15: the submit is never awaited inside the pump. Exactly one result per submit: a `{ drop }` answer or a throw
// is `ok: false` (the reducer puts the text back).
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const submit = async ($: any, text: string, id: number) => {
  let ok = false
  try {
    const r = await $.prompt.submit({ text, asUser: true })
    ok = !(r && typeof r.drop === 'string')
  } catch (err) {
    record($, 'event', 'prompt.submit.error', { id, error: String(err) })
  }
  record($, 'event', 'prompt.submit.result', { id, ok })
  await run($, () => dispatch($, { kind: 'submitResult', id, text, ok }))
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const perform = async ($: any, fx: Effect, box: string, since: number | undefined) => {
  if (('append' in fx || 'clearBox' in fx || 'submit' in fx) && !stillPending($, fx.id)) return
  if ('append' in fx) {
    const r = await fill($, fx.append, 'append')
    record($, 'effect', 'prompt.fill', { mode: 'append', id: fx.id, text: fx.append, ...r })
    await dispatch($, { kind: 'fillResult', id: fx.id, text: fx.append, ...r })
  } else if ('clearBox' in fx) {
    // S3: the box is read again just before the send's clear; if it is not, to the character, the box the turn read
    // (a key typed since), nothing is cleared or sent (a read that fails counts as changed). The window left is the
    // host's own, between this read and the clear (README, Limits).
    if (fx.clearBox === 'send') {
      const now = await readBox($)
      // an end raised during this read abandoned the send: nothing is cleared (clause 6)
      if (!stillPending($, fx.id)) return
      if (now !== box) {
        record($, 'event', 'send.boxChanged', { id: fx.id })
        await dispatch($, { kind: 'clearResult', id: fx.id, purpose: 'send', text: fx.text, isFilled: false, refusal: 'changed' })
        return
      }
    }
    const r = await fill($, '', 'replace')
    record($, 'effect', 'prompt.clear', { purpose: fx.clearBox, id: fx.id, text: fx.text, ...r })
    const result: Event = { kind: 'clearResult', id: fx.id, purpose: fx.clearBox, text: fx.text, ...r }
    // S4: the send clear's result joins the queue behind what a hook raised while the clear was in flight (a dialog
    // above all), so the reducer knows of it before the submit; one raised during that turn's own box read is known
    // through waitsPending (SC2). The scratch clear's result is reduced at once.
    if (fx.clearBox === 'send') void run($, () => dispatch($, result))
    else await dispatch($, result)
  } else if ('submit' in fx) {
    record($, 'effect', 'prompt.submit', { id: fx.id, text: fx.submit })
    void submit($, fx.submit, fx.id)
  } else if ('helper' in fx) {
    await sendBounded($, current, fx.helper)
  } else if ('startHelper' in fx) {
    // only a voice start's reduce asks for a helper; dispatch let it through with its `since`
    await open($, since)
  } else if ('stopHelper' in fx) {
    void stopTracked($)
  }
}

// A stop is kept until it settles, so a session end awaits only pending ones; a failed stop is logged, never thrown.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const stopTracked = ($: any): Promise<void> => {
  const p: Promise<void> = stop($)
    .catch(err => record($, 'event', 'process.stop.error', { error: String(err) }))
    .finally(() => { stops = stops.filter(x => x !== p) })
  stops.push(p)
  return p
}

// With no helper (test mode, VOICE_LOOP_HELPER=off) the op is only logged: that is where the E5 runs read `speak`.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const send = async ($: any, h: Handle | null, op: HelperOp | { op: 'quit' }) => {
  record($, 'effect', 'helper.op', { op, sent: h !== null })
  if (!h) return
  try {
    await $.process.send({ token: h.token, text: JSON.stringify(op) + '\n' })
  } catch (err) {
    record($, 'event', 'helper.send.error', { error: String(err) })
  }
}

// F-1: a send awaited inside the pump is bounded by the stop's 2 s (B6), so the off switch never wedges on a helper
// that stopped draining its input. Past the bound the turn goes on and the send is recorded when it settles. The host
// keeps sends in order, so every later send to that helper waits behind the stuck one: those go out unawaited until
// it settles.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const sendBounded = ($: any, h: Handle | null, op: HelperOp): Promise<void> => {
  const sent = send($, h, op)
  if (!h || h.stuck) return Promise.resolve()
  return new Promise<void>(resolve => {
    let done = false
    let timer: { cancel: () => void } | null = null
    const finish = () => {
      if (done) return
      done = true
      timer?.cancel()
      resolve()
    }
    void sent.then(finish)
    try {
      timer = $.clock.every(QUIT_WAIT_MS, () => {
        if (done) return
        h.stuck = true
        record($, 'event', 'helper.send.timeout', { op })
        void sent.then(() => {
          h.stuck = false
          record($, 'event', 'helper.send.late', { op })
        })
        finish()
      })
    } catch (err) {
      // m2: a timer call that throws never holds the pump either; the send goes on unawaited
      record($, 'event', 'clock.error', { error: String(err) })
      finish()
    }
  })
}

// The load timer (D18) ticks once a second while voice is starting, and only then.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const keepTicker = ($: any) => {
  const starting = st?.voice === 'starting'
  if (starting && !ticker) {
    ticker = $.clock.every(TICK_MS, () => void tick($))
  } else if (!starting && ticker) {
    ticker.cancel()
    ticker = null
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const tick = async ($: any) => {
  const now = await $.clock.now()
  await run($, () => dispatch($, { kind: 'tick', now }))
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const open = async ($: any, since: number | undefined) => {
  if (!setup || !argv || since !== lastCut) return
  let opened
  try {
    opened = await $.process.open({ argv, cwd: setup.root, env: { PYTHONIOENCODING: 'utf-8' } })
  } catch (err) {
    record($, 'effect', 'process.open', { argv, error: String(err) })
    await dispatch($, { kind: 'helperExit', asked: false, notStarted: String(err) })
    return
  }
  const h: Handle = { token: opened.token, exited: false, onExit: [] }
  current = h
  record($, 'effect', 'process.open', { argv, cwd: setup.root, pid: opened.pid })
  void readLoop($, h)
  // Clause 6 (README L2): a cut raised while the open was in flight found no handle to stop; this helper is stopped now.
  if (since !== lastCut) void stopTracked($)
}

// C18: `quit`, then the exit piece, then close (close ends the child's tree, so the helper gets its chance to
// release the lock and flush its log first). B6: one 2 s timer bounds the whole stop, the quit send and the close
// included. When it fires, close is issued if it was not yet, and the stop ends without awaiting it: a send or a
// close that never settles is left behind (`current` is already cleared, so nothing here acts on it again), and the
// close is recorded when and if it settles. So on that path the old helper's close may still be in flight when the
// stop ends. Not awaited inside the pump, except by start() replacing a live helper (up to the 2 s). A non-clear
// session end and a voice off issue it from their hook or command, outside the pump (clause 6); the end awaits it in
// its hook. With a stdout line from the old helper in flight (N-b), the read loop is parked behind the pump turn that
// awaits this stop, so the exit piece is not read and only the 2 s timer ends the wait: that path always takes the
// full 2 s.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const stop = async ($: any) => {
  const h = current
  current = null
  if (!h) return
  let closing: Promise<void> | null = null
  const close = (): Promise<void> => {
    if (!closing) {
      // An exit read before the close ended the token (d.ts: « The exit … ends the token »), so the host refuses the
      // close: that answer is expected. Any other refusal is an error.
      const released = h.released === true
      closing = (async () => {
        try {
          await $.process.close({ token: h.token })
        } catch (err) {
          record($, 'event', released ? 'process.close.released' : 'process.close.error', { error: String(err) })
        }
        record($, 'effect', 'process.close', { exited: h.exited })
      })()
    }
    return closing
  }
  // The quit and its exit-then-close chain start before the timer is armed: a timer call that throws (m2) still
  // leaves the quit sent and the close issued once the helper exits.
  const quit = send($, h, { op: 'quit' })
  await new Promise<void>(resolve => {
    let done = false
    let timer: { cancel: () => void } | null = null
    const finish = () => {
      if (done) return
      done = true
      timer?.cancel()
      resolve()
    }
    void quit
      .then(() => (h.exited ? undefined : new Promise<void>(r => { h.onExit.push(r) })))
      .then(close)
      .then(finish)
    // ponytail: $.clock.every as a one-shot timer, because the allow-list has no other timer call.
    timer = $.clock.every(QUIT_WAIT_MS, () => {
      void close()
      finish()
    })
  })
}

// Pieces, not lines: a buffer split on newline. A line from a handle that is no longer the current one is dropped,
// checked when its turn in the pump comes, so a /voice off and on queued ahead of it cannot let it through.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const readLoop = async ($: any, h: Handle) => {
  let buffer = ''
  for (;;) {
    let piece
    try {
      piece = await $.process.read({ token: h.token, as: 'text' })
      // only an exit piece read counts as the host's release; a failed read does not
      if (piece && 'exit' in piece) h.released = true
    } catch (err) {
      piece = { exit: { code: null, signal: null, error: String(err) } }
    }
    if (!piece || 'exit' in piece) {
      h.exited = true
      for (const f of h.onExit.splice(0)) f()
      record($, 'event', 'process.exit', { exit: piece?.exit ?? null, current: h === current })
      await run($, async () => {
        if (h === current) {
          current = null
          const ex = piece?.exit
          const why = (ex?.error ? String(ex.error) : '') || h.stderr || (ex?.code != null ? `exit code ${ex.code}` : ex?.signal ? `signal ${ex.signal}` : 'exit code unknown')
          await dispatch($, { kind: 'helperExit', asked: false, ...(h.line ? {} : { notStarted: why }) })
        }
      })
      return
    }
    if (piece.stream !== 'stdout' || typeof piece.text !== 'string') {
      record($, 'event', 'process.stderr', { text: String(piece.text ?? '').slice(0, 2000) })
      const err = String(piece.text ?? '').trim()
      if (err !== '') h.stderr = err.slice(0, 200)
      continue
    }
    buffer += piece.text
    let at = buffer.indexOf('\n')
    while (at >= 0) {
      const raw = buffer.slice(0, at).trim()
      buffer = buffer.slice(at + 1)
      at = buffer.indexOf('\n')
      if (raw !== '') {
        h.line = true
        await run($, () => (h === current ? helperLine($, raw) : dropped($, raw)))
      }
    }
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const dropped = async ($: any, raw: string) => {
  record($, 'event', 'helper.line.dropped', { raw: raw.slice(0, 2000) })
  // Clause 2: heard text that is dropped is counted on the status line.
  let ev: unknown
  try {
    ev = (JSON.parse(raw) as { ev?: unknown } | null)?.ev
  } catch {
    ev = undefined
  }
  if (ev !== 'text') return
  lostTexts++
  show($)
}

// Strict parse: not JSON, or not an object, is a bad line; an object without a string `ev` is logged and never
// reduced; anything else goes to the reducer, which ignores an unknown `ev`.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const helperLine = async ($: any, raw: string) => {
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    parsed = undefined
  }
  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
    record($, 'event', 'helper.badLine', { raw: raw.slice(0, 2000) })
    await dispatch($, { kind: 'badLine' })
    return
  }
  record($, 'event', 'helper.line', { line: parsed })
  if (typeof (parsed as { ev?: unknown }).ev !== 'string') return
  // S7: `kind` names the add-on's own events; a helper line never carries one into dispatch's checks.
  const line = { ...(parsed as Record<string, unknown>) }
  delete line.kind
  await dispatch($, line as HelperLine)
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const readFile = async ($: any, path: string): Promise<string | null> => {
  try {
    const text = await $.fs.read(path)
    return typeof text === 'string' ? text : null
  } catch {
    return null
  }
}

// The two files Roman writes (Input contract point 4), read at start and again at each /voice on. Any problem keeps
// voice off and names the file (D11: an unreadable config counts as voice_submit false).
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const loadFiles = async ($: any): Promise<string | null> => {
  if (!setup) return 'not set up'
  const configPath = join(setup.root, 'voice-loop.config.json')
  const phrasesPath = join(setup.root, 'phrases.json')
  cfg = { ...cfg, voiceSubmit: false }
  argv = null
  const configText = await readFile($, configPath)
  let config: Record<string, unknown> | null = null
  try {
    const c: unknown = configText === null ? null : JSON.parse(configText)
    config = c !== null && typeof c === 'object' && !Array.isArray(c) ? (c as Record<string, unknown>) : null
  } catch {
    config = null
  }
  if (!config) return `cannot read ${configPath}`
  if (typeof config.python !== 'string' || config.python.trim() === '') return `no "python" in ${configPath}`

  const phrasesText = await readFile($, phrasesPath)
  let phrases: string[] = []
  try {
    const p: unknown = phrasesText === null ? null : JSON.parse(phrasesText)
    if (p !== null && typeof p === 'object' && !Array.isArray(p)) {
      phrases = Object.values(p as Record<string, unknown>)
        .flatMap(v => (Array.isArray(v) ? v : []))
        .filter((x): x is string => typeof x === 'string' && x.trim() !== '')
    }
  } catch {
    phrases = []
  }
  if (phrasesText === null) return `cannot read ${phrasesPath}`
  if (phrases.length === 0) return `no phrases in ${phrasesPath}`

  const testLogDir = join(setup.cwd, 'voice-loop-test', 'logs')
  const logDir = typeof config.log_dir === 'string' && config.log_dir !== '' ? config.log_dir : DEFAULT_LOG_DIR
  // Shown as written: the helper resolves %LOCALAPPDATA% to the known folder, never from the environment (m4).
  const logPath = setup.testMode ? join(testLogDir, 'helper.log') : join(logDir, 'helper.log')
  cfg = { voiceSubmit: config.voice_submit === true, phrases, logPath, pasteForms: PASTE_FORMS }

  if (setup.helper === 'off') return null
  if (setup.replacement !== undefined) {
    // C2: the replacement helper is a JSON list of argv strings, run as given.
    try {
      const list: unknown = JSON.parse(setup.replacement)
      if (Array.isArray(list) && list.length > 0 && list.every(x => typeof x === 'string' && x !== '')) {
        argv = list as string[]
        return null
      }
    } catch {
      // falls through
    }
    return 'VOICE_LOOP_HELPER is not a JSON list of strings'
  }
  // K2: argv[0] is the config's python. K4: in test mode the real helper runs only on test audio, with its lock and
  // log inside the session's folder. H7: `-E`, so no PYTHON* variable of the environment (PYTHONPATH and its kind)
  // runs code inside the mic owner, and `-s`, so no usercustomize or .pth file of a user site that APPDATA chooses
  // does either (the helper adds the real user site itself). Not `-I`: it drops the cwd that `-m` needs.
  argv = [config.python, '-E', '-s', '-u', '-m', 'helper.main', '--config', configPath]
  if (setup.testMode) {
    if (!setup.audioDir) return 'no audio folder (VOICE_LOOP_AUDIO_DIR)'
    argv.push('--lock-path', join(setup.cwd, 'voice-loop-test', 'mic.lock'), '--log-dir', testLogDir, '--audio-dir', setup.audioDir)
  }
  return null
}

// `since`: the cut count when session.start was raised, read before `next(e)` (S1): a cut raised since has moved it.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const start = async ($: any, e: { cwd: string; isInteractive: boolean; surface: unknown }, since: number) => {
  // D14: the test switches count only with VOICE_LOOP_TEST=1 in a session whose folder is under the test root.
  const testMode = (await $.env.get('VOICE_LOOP_TEST')) === '1' && underRoot(e.cwd)
  const helperVar = testMode ? await $.env.get('VOICE_LOOP_HELPER') : undefined
  const off = helperVar === 'off'
  // D12: nothing at all in a session that is not interactive, except the test mode with no helper (E5, E6).
  if (!e.isInteractive && !off) return
  const eventLog = testMode ? await $.env.get('VOICE_LOOP_EVENT_LOG') : undefined
  setup = {
    root: parent($.plugin.root),
    cwd: slashes(e.cwd),
    testMode,
    helper: off ? 'off' : 'real',
    replacement: off ? undefined : helperVar,
    audioDir: testMode ? await $.env.get('VOICE_LOOP_AUDIO_DIR') : undefined,
    eventLog: underRoot(eventLog) ? (eventLog as string) : null,
  }
  if (eventLog && !setup.eventLog) log.error = 'event log ignored: outside the test root'
  let version: { version?: string; base?: string } = {}
  try {
    version = (await $.session.version()) ?? {}
  } catch {
    version = {}
  }
  record($, 'version', 'version', version)
  record($, 'event', 'session.start', { cwd: e.cwd, isInteractive: e.isInteractive, surface: e.surface, root: setup.root })

  problem = await loadFiles($)
  const checked = ((await readFile($, join(setup.root, 'checked-version.txt'))) ?? '').trim()
  // R5 (clause 6), on every branch: a live helper is quit and its close issued before the
  // state is replaced (except when the timer call throws (m2): then the close is issued only once the helper exits,
  // see stop()), and that close is settled first unless the stop's 2 s bound passed. On that timer path « voice
  // off » can show while the old close is still in flight, for the close's own time (about 170 ms live; F-2, accepted
  // with B2). One pump turn from the stop to the branch's dispatch, so no /voice-loop or open() slips into the wait.
  // A session end that came meanwhile wins (R4). B6: past the stop's 2 s bound the turn goes on with the close issued
  // but perhaps not settled; nothing here holds the old handle any more, and the host ends its children at an unload
  // or a reload.
  await run($, async () => {
    // An end raised since this start began, finished or not, wins before voice state or registration is touched
    // (config, argv, problem, setup and log.error were already written above, fail-closed: voice_submit may go off,
    // N-2): a finished end unlocks /voice-loop only (decision A), and a helper that /voice-loop opened after it
    // stays, with its status (G-3). S1: at a first start (no voice state yet) voice is still set up below, off, with
    // the « session ended » note, so /voice-loop exists once the end has finished.
    if (st && lastCut !== since) return
    if (current) await stopTracked($)
    // One raised during the stop wins too: its hook has already turned voice off.
    if (st && lastCut !== since) return
    // G-1, G-4: with an end in flight raised before this start began, the test switch's voice start below is refused
    // in dispatch, and the status says « session ended ».
    st = initial({ testMode, versionChecked: checked !== '' && checked === version.base })
    lostTexts = 0
    // `/voice` is a name Claude Code ships: registering it is refused and would skip this whole hook (validate,
    // 2.1.352). The command is `/voice-loop`; a refused registration is recorded, the status says so in place of the
    // start hint (a problem note still wins), and the start goes on.
    let refused = false
    try {
      // B13-a: `immediate`, so /voice-loop typed during a turn runs at once; it submits nothing to Claude.
      await $.command.register({ name: 'voice-loop', description: 'Turn voice on or off; /voice-loop status shows its state', argumentHint: '[status]', immediate: true })
    } catch (err) {
      record($, 'event', 'command.register.error', { error: String(err) })
      refused = true
    }

    // Voice starts only with /voice-loop (Roman, 19 Dec): a session start opens no helper and leaves voice off, whatever
    // started it. The one switch is test-only: VOICE_LOOP_HELPER=off under D14 (E5, E6) turns voice on through the
    // command's own way in, with no helper ever.
    if (lastCut !== since) {
      sayEnded($)
    } else if (problem) {
      st = { ...st, note: problem }
      show($)
    } else if (setup?.helper === 'off') {
      await dispatchOn($, since)
    } else {
      st = { ...st, note: refused ? REFUSED_NOTE : START_HINT }
      show($)
    }
  })
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const voiceCommand = async ($: any, args: string): Promise<string> => {
  if (!st || !setup) return 'voice is not available in this session'
  record($, 'event', 'command.run', { args })
  const arg = args.trim().toLowerCase()
  if (arg === 'status') {
    return [statusText(st), `misses: ${st.misses}`, `log: ${cfg.logPath}`, ...(setup.eventLog ? [`event log: ${setup.eventLog}`] : [])].join('\n')
  }
  if (arg !== '') return 'usage: /voice-loop, or /voice-loop status'
  if (live(st)) {
    // Clause 6: the off is a cut and stops the helper now, not at its pump turn; that turn only reduces it (its reduce
    // needs the box: held text is appended). A heard text still queued behind it is dropped and counted (README L9).
    lastCut++
    if (current) void stopTracked($)
    offing++
    show($)
    await run($, async () => {
      try {
        await dispatch($, { kind: 'voice', on: false, now: await $.clock.now(), helper: setup?.helper ?? 'real' })
      } finally {
        offing--
        show($)
      }
    })
    return statusText(st)
  }
  const since = lastCut
  await run($, async () => {
    // N2: while a session end is in flight, open() is closed (R4): say so now, before any file is read. Once none is,
    // this is a normal on (decision A); a cut raised after this command was typed refuses it too, whenever its turn
    // comes (S2: tokens say « running now », not « raised since »); dispatch checks again after the waits (G-8).
    if (endInFlight() || lastCut !== since) return sayEnded($)
    problem = await loadFiles($)
    if (problem || !st) {
      if (st) st = { ...st, note: problem }
      show($)
      return
    }
    await dispatchOn($, since)
    // Fact 5c: a section is sent only if it was there from the thread's first request.
    if (st && live(st) && threadSection === false) {
      st = { ...st, note: NEXT_THREAD }
      show($)
    }
  })
  return problem ?? statusText(st)
}

// N2, N-a, G-8: an on refused for a session end in flight; the status says why.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const sayEnded = ($: any) => {
  problem = null // N-a: the reply is the status text; the next start() reloads the files
  if (st) st = { ...st, note: 'session ended' }
  show($)
}

// A key or a paste stops the speech (D6), observed only: `next(e)`'s answer is returned as it is, at once. An edit
// raised while one of this add-on's own fills is in flight is ignored (preflight R14).
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export const onPromptEdit = async ($: any, e: any, next: any) => {
  const result = await next(e)
  if (st) {
    record($, 'event', 'prompt.edit', { hasKey: !!e?.key, ignored: fills > 0 })
    if (fills === 0) void run($, () => dispatch($, { kind: 'typed' }))
  }
  return result
}

export const register: Register = on => {
  reset()

  on('session.start', async ($, e, next) => {
    const since = lastCut
    const result = await next(e)
    await start($, e, since)
    return result
  })

  on('session.state', async ($, e, next) => {
    // SC2: counted from the hook's entry until its own turn has reduced it (or it was never queued)
    const waiting = st !== null && e.status === 'waiting'
    if (waiting) waitsPending++
    let queued = false
    try {
      const result = await next(e)
      if (st) {
        record($, 'event', 'session.state', { status: e.status, waitingFor: e.waitingFor })
        queued = true
        void run($, async () => {
          try {
            await dispatch($, { kind: 'session', status: e.status, waitingFor: e.waitingFor ?? null })
          } finally {
            if (waiting) waitsPending--
          }
        })
      }
      return result
    } finally {
      if (waiting && !queued) waitsPending--
    }
  })

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    if (st) {
      record($, 'event', 'turn.complete', { reason: e.reason, agentId: e.agentId, answer: String(e.answer ?? '').slice(0, 4000) })
      void run($, () => dispatch($, { kind: 'turn', answer: String(e.answer ?? ''), reason: e.reason, isSubagent: e.agentId !== undefined }))
    }
    return result
  })

  // `clear`: the same process goes on, voice too (no session.start follows). Any other end is a cut and acts here, at
  // the hook's entry and never through the pump (S1, S2, clause 6), whether voice is set up yet or not: voice state is
  // reduced to off (sessionEnd reads no box: voice off, unsent text dropped and counted), the helper is told to quit,
  // and its stop is awaited here, up to its 2 s. A voice start asked for before it, or an open in flight, then opens or
  // keeps nothing (lastCut).
  on('session.end', async ($, e, next) => {
    // G-2 (fail-closed): the thread that goes on after any other end (/resume) may drop a section added now, so the
    // next-thread note shows; it goes at the first voice send (the status then replaces it, live), or at a /clear
    // that starts a fresh thread. Also during a first start, before voice state exists.
    threadSection = e.reason === 'clear' ? null : false
    if (st) {
      record($, 'event', 'session.end', { reason: e.reason })
      if (e.reason === 'clear' && st.note === NEXT_THREAD) {
        st = { ...st, note: null }
        show($)
      }
    }
    if (e.reason !== 'clear') {
      const id = ++lastCut
      endTokens.add(id)
      if (st) {
        st = reduce(st, { kind: 'sessionEnd' }, '', cfg).state
        show($)
        keepTicker($)
      }
      if (current) void stopTracked($)
      // none settles with a rejection: stopTracked() catches
      await Promise.all(stops)
      endTokens.delete(id)
    }
    return next(e)
  })

  on('prompt.edit', onPromptEdit)

  // The section goes in while voice is on or starting: the helper takes seconds to load, and a section missing from
  // a thread's first request is never sent (fact 5c).
  on('prompt.compose', async ($, e, next) => {
    const result = await next(e)
    if (!st) return result
    const add = live(st)
    if (threadSection === null) threadSection = add
    record($, 'event', 'prompt.compose', { model: e.model, added: add })
    if (!add) return result
    return { ...result, sections: [...result.sections, { id: SECTION_ID, text: voiceSection(), scope: 'session' as const }] }
  })

  on('command.run', { command: 'voice-loop' }, async ($, e) => ({ text: await voiceCommand($, e.args) }))
}
