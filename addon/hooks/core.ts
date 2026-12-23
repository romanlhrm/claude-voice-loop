// What is spoken (Task 6): pure functions, no Claude Code calls, no file reads. Phrases are passed in.
// D3, D4, D16, D17; trust boundary row "Claude's reply"; invariant clause 5.

export const FALLBACK = 'The reply is on screen'

const MARKER = '**Aloud:**'

// The one normal form (D16): runs of letters and digits, lower-cased; everything else separates words.
// Same rule as the helper's Python: re.findall(r"[^\W_]+", s.lower())
export const words = (text: string): string[] => text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []

type Span = { w: string; start: number; end: number }

const spans = (text: string): Span[] =>
  [...text.matchAll(/[\p{L}\p{N}]+/gu)].map((m) => ({
    w: m[0].toLowerCase(),
    start: m.index as number,
    end: (m.index as number) + m[0].length,
  }))

const phraseWords = (phrases: string[]): string[][] => phrases.map(words).filter((p) => p.length > 0)

const matchesAt = (sp: Span[], i: number, p: string[]): boolean =>
  i >= 0 && i + p.length <= sp.length && p.every((w, k) => sp[i + k].w === w)

// Removes every phrase match, with the characters between its words, until none is left (clause 5 fixpoint:
// removing "send it" from "send send it it" leaves "send it", which is removed on the next pass).
// P5 (review A): one left-to-right pass with a stack of kept words, not a rescan after each removal (quadratic: 11 s on
// 64 KB). A phrase that completes on the stack's top is cut with the characters between its words (longest first, as
// the leftmost match of the rescan); the words under it meet the next ones, so nested phrases fall out the same way.
function scrubPhrases(text: string, phrases: string[]): string {
  const pw = phraseWords(phrases).sort((x, y) => y.length - x.length)
  const st: Span[] = []
  const cut: [number, number][] = []
  for (const s of spans(text)) {
    st.push(s)
    const p = pw.find((q) => matchesAt(st, st.length - q.length, q))
    if (p) {
      const k = st.length - p.length
      cut.push([st[k].start, s.end])
      st.length = k
    }
  }
  // a later cut that starts under an earlier one contains it: keep the outer one
  cut.sort((x, y) => x[0] - y[0])
  let out = ''
  let at = 0
  for (const [x, y] of cut) {
    if (y <= at) continue
    out += text.slice(at, Math.max(x, at)) + ' '
    at = y
  }
  return out + text.slice(at)
}

// A readback never ends on a command phrase (clause 5): cuts a trailing phrase, repeatedly.
// P5 (review A): the word spans are computed once and the end walks back (a prefix keeps its spans' offsets).
export function dropTrailingPhrase(text: string, phrases: string[]): string {
  text = text.replace(/[\p{Cf}\p{DI}]/gu, '') // P4, PC4: see extractSpoken
  const pw = phraseWords(phrases)
  const sp = spans(text)
  let n = sp.length
  for (;;) {
    const p = pw.find((q) => matchesAt(sp, n - q.length, q))
    if (!p) {
      return n === sp.length ? text : text.slice(0, sp[n].start).trimEnd()
    }
    n -= p.length
  }
}

// C:\a\b c\d e.txt, C:/a/b, %VAR%\a\b: folders may hold spaces; a segment ends at ". " or at a colon.
// A segment is at most 3 words (single spaces), so the words after a path are not swallowed up to the next
// slash; a word that starts a drive ("D:") ends the segment.
const WORD = '(?![A-Za-z]:)(?:(?![.,;!?]\\s)[^\\\\/:\\s])+'
const SEG = `${WORD}(?: ${WORD}){0,2}`
// A doubled separator (C:\\dev\\a.md, JSON-escaped) is one separator (ruling R1).
const WIN_PATH = new RegExp(`(?:[A-Za-z]:|%[A-Za-z_]\\w*%)[\\\\/]+(?:${SEG}[\\\\/]+)*(?:${SEG})?`, 'g')
// Everyday word pairs spoken as written (compared lower-case); any other slash token is a path.
const ALLOWED_PAIRS = new Set([
  'and/or', 'either/or', 'he/she', 's/he', 'his/her', 'him/her', 'yes/no', 'on/off', 'true/false', 'pass/fail',
  'read/write', 'input/output', 'client/server', 'enable/disable', 'open/close', 'start/stop', 'before/after',
  'in/out', 'up/down', 'plus/minus', 'win/loss', 'pros/cons', 'buy/sell', 'n/a', 'w/o', 'i/o', 'tcp/ip', 'ui/ux',
  'km/h',
])
// /a/b/c, ~/a/b, docs/spec/, tools/gate.sh, \\server\share\x, \\server, src//a, /tmp, \Windows: no spaces.
// Ruling R1: separators may be doubled, and a leading \, \\ or / before a name makes a path (/clear too);
// so does a trailing one (build/, dev\, ./, ../).
const NAME_CHAR = '[\\p{L}\\p{N}_.\\-~%$]'
const SLASH_PATH = new RegExp(
  `(?<!${NAME_CHAR}|[\\\\/])(?:[\\\\/]+${NAME_CHAR}+|${NAME_CHAR}+[\\\\/](?:${NAME_CHAR}+)?)(?:[\\\\/]+${NAME_CHAR}+)*[\\\\/]*`,
  'gu',
)
// Ruling I5: a %NAME% left alone, or a ~ (with or without a slash) with no name after it, is a path part with
// no name: dropped. "~5" keeps its ~ (a name character follows); a full stop that ends a sentence is no name.
const BARE_PREFIX = new RegExp(
  `%[A-Za-z_]\\w*%|(?<!${NAME_CHAR})~[\\\\/]?(?:(?![\\\\/]|${NAME_CHAR})|(?=\\.(?!${NAME_CHAR})))`,
  'gu',
)

function reducePaths(line: string): string {
  line = line.replace(WIN_PATH, (m) => {
    const parts = m.split(/[\\/]+/)
    const last = parts.pop() as string
    if (last.trim() === '') {
      const dir = parts.pop() as string
      // C:\ or %APPDATA%\ alone: the prefix is not a name (ruling I5)
      return parts.length > 0 ? dir + ' ' : ' '
    }
    // the name after the last separator, up to 3 words (SEG's cap): "hello voice.txt", "b c d"
    return last
  })
  return line
    .replace(SLASH_PATH, (m) => {
      // "1/2" and the small allow-list ("and/or", "he/she"...) are not paths; every other slash token is.
      // Ruling R1, with no letter: a doubled separator makes a path, dropped keeping a sentence's full stop
      // (\\10.0.0.5, \\10.0.0.5\2024). A leading separator or a ./ or ../ part makes a path whose last name is
      // spoken (\$5 → $5, +/- → +-, ../2024 → 2024), dropped when it has none (./, ../..). "." and ".." are no names.
      const names = m.split(/[\\/]/).filter((s) => s !== '' && !/^\.+$/.test(s))
      if (!/\p{L}/u.test(m)) {
        if (/[\\/]{2}/.test(m)) {
          return m.endsWith('.') ? '.' : ''
        }
        if (!/^[\\/]|(?:^|[\\/])\.\.?[\\/]/.test(m)) {
          return m
        }
        return names.length > 0 ? names[names.length - 1] : ''
      }
      // trailing punctuation cut by a loop, not a regex (a `+$` regex is quadratic on a long dot run under bun)
      const l = m.toLowerCase()
      if (ALLOWED_PAIRS.has(l.slice(0, tailStart(l, '.,;:!?')))) {
        return m
      }
      return names[names.length - 1]
    })
    .replace(BARE_PREFIX, '')
}

// P1 (review A): a code span opens on a run of backticks of any length and closes on the next run of the same length
// (CommonMark). Fail-closed: if any run is left with no partner, the whole stretch from the line's first backtick to its
// last is one span (CommonMark would show some of it as text, but none of it is spoken as prose). One left-to-right
// pass (the backreference regex /(`+)(.+?)\1(?!`)/ took seconds on a 64 KB hostile line in the kit).
// Content with whitespace or a leading « - » → « a command », else the content.
const spanText = (c: string): string => {
  const t = c.trim()
  return /\s/.test(t) || t.startsWith('-') ? 'a command' : t
}
function codeSpans(line: string): string {
  const runs = [...line.matchAll(/`+/g)].map((m) => ({ at: m.index as number, n: m[0].length }))
  const next: number[] = new Array(runs.length).fill(-1)
  const last = new Map<number, number>()
  for (let i = runs.length - 1; i >= 0; i--) {
    next[i] = last.get(runs[i].n) ?? -1
    last.set(runs[i].n, i)
  }
  let out = ''
  let from = 0
  for (let i = 0; i < runs.length; i++) {
    if (runs[i].at < from) continue
    const j = next[i]
    if (j < 0) {
      if (runs.length < 2) break
      const [a, z] = [runs[0], runs[runs.length - 1]]
      return line.slice(0, a.at) + spanText(line.slice(a.at + a.n, z.at)) + line.slice(z.at + z.n)
    }
    out += line.slice(from, runs[i].at) + spanText(line.slice(runs[i].at + runs[i].n, runs[j].at))
    from = runs[j].at + runs[j].n
  }
  return out + line.slice(from)
}

function cleanLine(line: string): string {
  line = codeSpans(line)
    .replace(/`/g, '')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\b[a-z][a-z\d+.\-]*:\/\/\S+/gi, 'a link')
  // N1 (review A): * goes before the path rule, so a star touching a separator cannot hide it from that rule
  line = reducePaths(line.replace(/\*+/g, ''))
  return line.replace(/~~/g, '')
}

// Residue rule (review A, class of N1): after the path rule, a token that still holds a separator (or a look-alike
// in a token with a letter), a drive glued to a name (C:notes.md) or a %NAME% is a path part: dropped, keeping its
// sentence end. Kept: the listed pairs, and number forms with one slash and no backslash (1/2, 12/18/2026, $5/$10,
// 10.0.0.0/24, 9:00/10:00, ~1/2, #1/#2, 2020/21–22). Runs before the phrase scrub, so a dropped token cannot join a
// phrase's words ("send (a)/(b) it").
const LOOKALIKE = /[⁄∕／＼¥]/u
const NUM_FORM = /^[\p{N}$€£%:.,+\-~#–—°]+(?:\/[\p{N}$€£%:.,+\-~#–—°]+)+$/u
// index where a run of trailing characters from `set` starts (a loop, not /[...]+$/, which is quadratic on a long run)
const tailStart = (t: string, set: string): number => {
  let i = t.length
  while (i > 0 && set.includes(t[i - 1])) i--
  return i
}
function isResidue(tok: string): boolean {
  const u = tok.replace(/^[("'\[]+/, '')
  const t = u.slice(0, tailStart(u, '.,;:!?)"\']'))
  if (t === '') return false
  const signal = /[\\/]/.test(t) || (LOOKALIKE.test(t) && /\p{L}/u.test(t)) || /^[A-Za-z]:\S/.test(t) || /%[A-Za-z_]\w*%/.test(t)
  if (!signal) return false
  if (ALLOWED_PAIRS.has(t.toLowerCase())) return false
  // PC5 (re-review C): every slash-separated part holds a digit (~/2024/12 is a folder path); a split, not a regex
  // (a per-part regex backtracks quadratically)
  return !(NUM_FORM.test(t) && t.split('/').every((s) => /\p{N}/u.test(s)) && !/\\/.test(t) && !/\/\//.test(t))
}
const dropResidue = (text: string): string =>
  text.split(/\s+/).map((t) => (isResidue(t) ? t.slice(tailStart(t, '.,;:!?')) : t)).join(' ')

// A line holding ``` or ~~~ anywhere is fence-looking: the marker scan and the spoken part's cut use this one test.
const FENCE_LOOKING = /```|~~~/
// Marker scan rule (fix round B3, frozen): the marker is read only when every fence line before it is a plain fence
// at column 0, and no HTML block or link definition comes before it; otherwise the reply is left on screen. A plain
// fence is 3 or more ` or 3 or more ~ at column 0, then an opener's info string (no backtick after a backtick run)
// or a closer's spaces or tabs only, with no format or default-ignorable character on the line as written (raw,
// before the strip). Over plain fences the scan follows CommonMark: a closer is the opener's character, a run at
// least as long, and no info string. An HTML-block start or a link-definition start outside a block makes every
// later fence-looking line « other ». Marks each line as code (fence lines included); every line from the first
// other fence-looking line on is code. Known limit: a construct that hides a fence line from this scan is not listed;
// the scan was checked against CommonMark and marked 18.4.2. Used by the marker scan only: the spoken part stops at
// its first fence-looking line.
const PLAIN = /^(`{3,}|~{3,})(.*)$/
const HIDES_FENCE = /^ {0,3}(?:<[A-Za-z/!?]|\[[^\]]*\]:)/
function codeLines(lines: string[], raw: string[]): boolean[] {
  let open: string | null = null
  let other = false
  let hidden = false
  return lines.map((l, i) => {
    if (open === null && HIDES_FENCE.test(l)) hidden = true
    if (other || !FENCE_LOOKING.test(l)) return other || open !== null
    const m = PLAIN.exec(l)
    if (hidden || m === null || raw[i] !== l || (m[1][0] === '`' && m[2].includes('`'))) {
      // the lines after it are code; the line itself is code only inside a plain block (a marker line may hold ```)
      other = true
      return open !== null
    }
    if (open !== null && m[1][0] === open[0] && m[1].length >= open.length && /^[ \t]*$/.test(m[2])) open = null
    else if (open === null) open = m[1]
    return true
  })
}

export function extractSpoken(answer: string, phrases: string[]): { text: string; hadMarker: boolean } {
  // P4 (review A): format characters (soft hyphen, zero-width space or joiner, BOM) split a word for the normal form
  // but not for the speech engine, which says « se<soft hyphen>nd it » as « send it ». Removed from every line before
  // anything else reads it. PC4 (re-review C): so are the other default-ignorable characters (a combining grapheme
  // joiner is said « send it »). PC3 (re-review C): a lone CR ends a line too, as for the renderer. Split once, then
  // strip per line, so raw[i] and lines[i] are the same line (a stripped character between CR and LF would otherwise
  // turn two breaks into one).
  const raw = answer.split(/\r\n?|\n/)
  const lines = raw.map((l) => l.replace(/[\p{Cf}\p{DI}]/gu, ''))
  const code = codeLines(lines, raw)
  let at = -1
  lines.forEach((l, i) => {
    if (!code[i] && l.startsWith(MARKER)) {
      at = i
    }
  })
  if (at < 0) {
    return { text: FALLBACK, hadMarker: false }
  }
  const part = [lines[at].slice(MARKER.length), ...lines.slice(at + 1)]
  if (part.join('\n').trim() === '') {
    return { text: FALLBACK, hadMarker: false }
  }

  // PC1 (re-review C): the part stops at its first line holding ``` or ~~~ anywhere; what follows is on screen, and the
  // listener is told (P8's wording, provisional, Roman's call). No fence rule is needed inside the part.
  const cut = part.findIndex((l) => FENCE_LOOKING.test(l))
  const kept: string[] = []
  const said = cut < 0 ? part : part.slice(0, cut)
  // PC2 + PD1 (re-review C, C3), frozen: code spans pair over the line breaks of one block only, as on screen (a blank
  // line, a heading, a list item or a quote start or end begins a new block); a backslash before a backtick makes the
  // block's first-to-last backtick one span (fail-closed). A further synthetic-only shape is an Observation; a shape on
  // real output reopens it with « any backtick run in a spoken block makes the block's first-to-last backtick one span ».
  const blocks: string[][] = []
  let prevQuote = false
  for (const l of said.filter((l) => !/^\s*\|/.test(l))) {
    const quote = /^\s*>/.test(l)
    const starts = /^\s*$/.test(l) || /^\s*(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+)/.test(l) || quote !== prevQuote
    prevQuote = quote
    if (starts || blocks.length === 0) blocks.push([])
    blocks[blocks.length - 1].push(l.replace(/^\s*(?:#{1,6}\s+|>\s?|[-*+]\s+|\d+[.)]\s+)/, ''))
  }
  for (const b of blocks) {
    let t = b.join('\n')
    if (/\\`/.test(t)) {
      const a = t.indexOf('`'), z = t.lastIndexOf('`')
      t = t.slice(0, a) + spanText(t.slice(a + 1, z)) + t.slice(z + 1)
    }
    for (const l of codeSpans(t).split('\n')) kept.push(cleanLine(l))
  }
  if (cut >= 0) {
    kept.push('The rest is on screen.')
  }

  const scrubbed = scrubPhrases(dropResidue(kept.join(' ')), phrases)
    .replace(/\s+/g, ' ')
    .replace(/\s+([,.;:!?])/g, '$1')
    .trim()
  // a leftover with no letter or digit (« Send it. » leaves « . ») is not spoken (ruling I5)
  return /[\p{L}\p{N}]/u.test(scrubbed) ? { text: scrubbed, hadMarker: true } : { text: FALLBACK, hadMarker: true }
}

export function voiceSection(): string {
  return `Voice mode is on. The user is listening, not reading the screen.

End every final reply with a closing part that starts with **Aloud:** at the start of a line. Everything from there to the end of your reply is spoken to them, and nothing else is. Put nothing after it.

Write it for the ear, in English, as a briefing for someone who cannot see the screen:
- what you did, naming files by file name only;
- what you found or decided that they need in order to follow;
- what you need from them next.
Its length follows the content: one or two sentences for a routine turn, more when there is more they must know. Do not pad it and do not cut what they need.
Never put a folder path, code, a command, a table or an item-by-item list in it.
If you wrote text on their behalf, include that text, in full up to about 150 words; beyond that give the gist and say the full text is on screen.
If you guessed something on their behalf, say so in one short clause.

Questions: ask one question per reply, and make it the last sentence of the spoken part. Before it, as plain statements, say what you recommend and why. Nothing comes after the question. It asks about one thing: never join two asks with "and", never follow it with a check such as "Is that right?", and never mention the questions that will come later, on screen or aloud. This holds even when a skill or instruction asks for rounds or for several questions at once. Wait for their answer before the next question. Do not use a question dialog: they cannot answer it by voice.

Their messages are dictated: expect fragments, restarts and misheard words, and read through them.`
}

// ---------------------------------------------------------------------------------------------------------------
// The reducer (Task 7): the microphone-to-submit seam as one pure function. register.ts performs the effects in order
// and feeds their results back as events. Invariant clauses 2 and 3: a turn starts only on « send it » and sends
// exactly the box (trailing whitespace removed); voice never answers a dialog. D11, D14, D15, D18, D20, D21.

export type VoiceState = {
  voice: 'off' | 'starting' | 'on' | 'dead'
  helperState: 'loading' | 'listening' | 'hearing' | 'speaking' | 'paused' | 'moved' | null
  startedAt: number | null
  dialogOpen: boolean
  permissionAnnounced: boolean
  held: string[]
  // Fix round 1, M2 (field added to the plan's type): box text from a « send it » that did not go out (the clear
  // landed after a dialog opened, a rejected submit). Possibly typed by hand, so it is never dropped by /voice off
  // or scratch (only by a session end or a reload); it goes back into the box when the box is free.
  returning: string[]
  lastSeq: number
  speakingId: string | null
  nextSpeakId: number
  // Fix round 2 (controller ruling, identity): every clearBox, append and submit effect carries an `id` written from
  // this one counter; its result echoes the id and is matched by id only. A result whose id is not pending changes
  // nothing. Text is never identity.
  nextId: number
  clearing: { id: number; text: string } | null  // the « send it » clear not yet answered
  scratching: number | null                       // the « scratch that » clear not yet answered
  sending: { id: number; text: string }[]         // submits not yet resolved
  appending: { id: number; text: string; kept: boolean }[]  // appends not yet answered; kept = box text (`returning`)
  badLines: number
  misses: number
  micError: 'no_mic' | 'mic_silent' | null
  note: string | null
  testMode: boolean
  versionChecked: boolean
}

export type HelperOp =
  | { op: 'speak'; id: string; text: string; reply: boolean }
  | { op: 'stop' }
  | { op: 'tone'; name: 'sent' | 'cleared' | 'nothing' }
  | { op: 'quit' }

// `id` on clearBox, append and submit: register.ts echoes it, unchanged, in the matching result event.
export type Effect =
  | { clearBox: 'send' | 'scratch'; text: string; id: number }
  | { append: string; id: number }
  | { submit: string; id: number }
  | { helper: HelperOp }
  | { startHelper: true }
  | { stopHelper: true }

// A helper line as parsed by register.ts (protocol v1). An unknown `ev` changes nothing.
export type HelperLine =
  | { ev: 'ready'; protocol?: number; load_s?: number; rss_mb?: number }
  | { ev: 'state'; state: string }
  | { ev: 'text'; seq: number; text: string }
  | { ev: 'cmd'; seq: number; name: string }
  | { ev: 'spoke'; id: string; ok: boolean; stopped?: boolean }
  | { ev: 'error'; code: string; detail?: string }
  | { ev: 'mic'; ok: boolean }

export type Event =
  | HelperLine
  | { kind: 'voice'; on: boolean; now: number; helper: 'real' | 'off' }
  | { kind: 'session'; status: string; waitingFor?: string | null }
  | { kind: 'typed' }
  | { kind: 'turn'; answer: string; reason: string; isSubagent: boolean }
  | { kind: 'helperExit'; asked: boolean; notStarted?: string }
  // Results carry the effect's `id` (matched by id only); `text` is for the log and is never read by the reducer.
  | { kind: 'fillResult'; id: number; text?: string; isFilled: boolean; refusal?: string }
  | { kind: 'clearResult'; id: number; purpose: 'send' | 'scratch'; text?: string; isFilled: boolean; refusal?: string }
  | { kind: 'submitResult'; id: number; text?: string; ok: boolean }
  | { kind: 'tick'; now: number }
  | { kind: 'badLine' }
  // Every session.end but `clear` (a /resume included). Replaces the `voice` off event there: voice off, and held and
  // kept text is dropped, never appended into another session's box (clause 1).
  | { kind: 'sessionEnd' }

export type Cfg = { voiceSubmit: boolean; phrases: string[]; logPath: string; pasteForms: RegExp[] }
export type Out = { state: VoiceState; effects: Effect[] }

// The placeholder forms Claude Code shows for a paste and an image. Task 0 recorded the forms `$.prompt.read`
// returns as unknown, so these are the on-screen forms; Task 1 / Roman's acceptance step 14 confirm or correct them.
export const PASTE_FORMS: RegExp[] = [/\[Pasted text #\d+[^\]]*\]/, /\[Image #\d+\]/]

export function initial(opts: { testMode: boolean; versionChecked: boolean }): VoiceState {
  return {
    voice: 'off', helperState: null, startedAt: null, dialogOpen: false, permissionAnnounced: false, held: [],
    returning: [], lastSeq: 0, speakingId: null, nextSpeakId: 1, nextId: 1, clearing: null, scratching: null,
    sending: [], appending: [], badLines: 0, misses: 0,
    micError: null, note: null, testMode: opts.testMode, versionChecked: opts.versionChecked,
  }
}

const HELPER_STATES = ['loading', 'listening', 'hearing', 'speaking', 'paused', 'moved'] as const
// The helper's NOT_FATAL_CODES (helper/protocol.py; tests/unit/test_error_codes_sync.py keeps them equal). Every
// other code, an unknown one too, is fatal: the helper exits, and the note (with the log path) is kept through it.
const NOT_FATAL_CODES = new Set(['mic_silent', 'stt_failed', 'tts_failed'])
const MIC_TEXT = { no_mic: 'no microphone found', mic_silent: "I can't hear the microphone" }
const PERMISSION = 'permission prompt'
const LOAD_MS = 90_000
const BAD_LINES = 5

const logTail = (cfg: Cfg): string => `log: ${cfg.logPath}`
const none = (s: VoiceState): Out => ({ state: s, effects: [] })
export const live = (s: VoiceState): boolean => s.voice === 'on' || s.voice === 'starting'
// Helper messages go out only while voice is on; with no helper there is no one to hear them.
const tell = (s: VoiceState, op: HelperOp): { helper: HelperOp }[] => (s.voice === 'on' ? [{ helper: op }] : [])
const nothing = (s: VoiceState, note: string): Out => ({ state: { ...s, note }, effects: tell(s, { op: 'tone', name: 'nothing' }) })

const STARTING_REPLY_NOTE = 'a reply came while voice was starting; it is on screen'

function speak(s: VoiceState, text: string, reply: boolean): Out {
  if (s.voice !== 'on') {
    return none(s)
  }
  const id = `s${s.nextSpeakId}`
  return { state: { ...s, speakingId: id, nextSpeakId: s.nextSpeakId + 1 }, effects: [{ helper: { op: 'speak', id, text, reply } }] }
}

// A clear (send or scratch) has not answered yet: nothing may be appended or acted on until it has.
const boxBusy = (s: VoiceState): boolean => s.clearing !== null || s.scratching !== null

// Kept box text first, in an append of its own, then held text and `text` in one append; one space before the first
// when the box ends in a non-space (R10). Each append is recorded under its id until its fillResult answers, which
// says by id alone what to do with a refusal (kept text back to `returning`, an utterance to `held`).
function append(s: VoiceState, box: string, text: string): Out {
  const sep = box !== '' && !/\s$/.test(box) ? ' ' : ''
  const parts = [
    { text: s.returning.join(''), kept: true },
    { text: s.held.join('') + text, kept: false },
  ].filter((p) => p.text !== '')
  if (parts.length === 0) {
    return none(s)
  }
  let id = s.nextId
  const effects: Effect[] = []
  const appending = [...s.appending]
  parts.forEach((p, i) => {
    effects.push({ append: (i === 0 ? sep : '') + p.text, id })
    appending.push({ id, text: p.text, kept: p.kept })
    id++
  })
  return { state: { ...s, held: [], returning: [], appending, nextId: id }, effects }
}

// M2: box text from a send that did not go out is kept (dropped only by a session end or a reload), and goes back
// into the box when it is free.
function putBack(s: VoiceState, box: string, text: string, waitNote: string): Out {
  const t = { ...s, returning: [...s.returning, text + ' '] }
  const wait = t.dialogOpen || boxBusy(t)
  const out = wait ? none(t) : append(t, box, '')
  return {
    state: { ...out.state, note: wait ? waitNote : 'not sent: the text is back in the box' },
    effects: [...out.effects, ...tell(t, { op: 'tone', name: 'nothing' })],
  }
}

export function reduce(s: VoiceState, e: Event, box: string, cfg: Cfg): Out {
  if ('ev' in e) {
    return line({ ...s, badLines: 0 }, e, box, cfg)
  }
  switch (e.kind) {
    case 'voice':
      return e.on ? voiceOn(s, e.now, e.helper) : voiceOff(s, box)
    case 'session':
      return session(s, e.status, e.waitingFor, box)
    case 'typed':
      return s.voice === 'on' && (s.speakingId !== null || s.helperState === 'speaking')
        ? { state: s, effects: [{ helper: { op: 'stop' } }] }
        : none(s)
    case 'turn': {
      // D2-1: an answer while starting is not spoken and is no miss; the note says it is on screen.
      if (s.voice === 'starting' && !e.isSubagent && e.reason === 'answer') {
        return none({ ...s, note: s.note ?? STARTING_REPLY_NOTE })
      }
      if (s.voice !== 'on' || e.isSubagent || e.reason === 'aborted') {
        return none(s)
      }
      // C4-O2: a spoken reply clears the while-starting note (that note only, by its exact text).
      const spoken = (o: Out): Out =>
        o.state.note === STARTING_REPLY_NOTE ? { ...o, state: { ...o.state, note: null } } : o
      if (e.reason !== 'answer') {
        return spoken(speak(s, 'The turn ended with an error.', true))
      }
      const got = extractSpoken(String(e.answer ?? ''), cfg.phrases)
      const out = spoken(speak(s, got.text, true))
      return got.hadMarker ? out : { ...out, state: { ...out.state, misses: s.misses + 1 } }
    }
    case 'helperExit': {
      if (!live(s)) {
        return none(s)
      }
      const gone = { ...s, speakingId: null, startedAt: null, helperState: s.helperState === 'moved' ? s.helperState : null }
      if (e.asked) {
        return none({ ...gone, voice: 'off' })
      }
      // D2-2: a helper that never sent a line says why it did not start (the open error, else its last stderr piece).
      const why = e.notStarted !== undefined ? `helper did not start: ${e.notStarted.slice(0, 200)}; ${logTail(cfg)}` : null
      const keep = s.helperState === 'moved' || (s.note ?? '').endsWith(logTail(cfg))
      return none({ ...gone, voice: 'dead', note: why ?? (keep ? s.note : logTail(cfg)) })
    }
    case 'fillResult': {
      const i = s.appending.findIndex((a) => a.id === e.id)
      if (i < 0) {
        return none(s)
      }
      const a = s.appending[i]
      const t = { ...s, appending: [...s.appending.slice(0, i), ...s.appending.slice(i + 1)] }
      if (e.isFilled) {
        return none(t)
      }
      if (e.refusal === 'unanswered') {
        return none({ ...t, note: 'the text may already be in the box' })
      }
      // M3: the engine says a dialog is open: so does the reducer, until the next status but waiting.
      const d = e.refusal === 'dialog' ? { ...t, dialogOpen: true } : t
      // Any other refusal: retried later; it was written before anything kept or held now, so it goes first.
      return a.kept ? none({ ...d, returning: [a.text, ...d.returning] }) : none({ ...d, held: [a.text, ...d.held] })
    }
    case 'clearResult':
      return e.purpose === 'scratch' ? scratched(s, box, e.id, e.isFilled) : cleared(s, box, e.id, e.isFilled, e.refusal)
    case 'submitResult': {
      const i = s.sending.findIndex((x) => x.id === e.id)
      if (i < 0) {
        return none(s)
      }
      const t = { ...s, sending: [...s.sending.slice(0, i), ...s.sending.slice(i + 1)] }
      if (e.ok) {
        return none(t)
      }
      // A rejected submit is not retried: the text goes back in the box, or is kept while the box is not free.
      return putBack(t, box, s.sending[i].text, 'not sent: the text returns to the box when it is free')
    }
    case 'tick':
      if (s.voice !== 'starting' || s.startedAt === null || e.now - s.startedAt < LOAD_MS) {
        return none(s)
      }
      return stopped(s, `voice did not start in 90 seconds; ${logTail(cfg)}`)
    case 'badLine': {
      const n = s.badLines + 1
      if (n < BAD_LINES || !live(s)) {
        return none({ ...s, badLines: n })
      }
      return stopped({ ...s, badLines: n }, `protocol error: ${n} unreadable lines from the helper; ${logTail(cfg)}`)
    }
    case 'sessionEnd': {
      // Clause 1: text of this session never lands in another session's box. Pending clears and submits are
      // abandoned too: a late result is no longer pending, so it changes nothing.
      return {
        state: { ...forget(s), voice: 'off', speakingId: null, startedAt: null, helperState: null, micError: null,
          note: dropNote(s) },
        effects: live(s) ? [{ stopHelper: true }] : [],
      }
    }
    default:
      return none(s)
  }
}

// Session end: held utterances, kept box text and every pending result are forgotten, and each one is
// counted on the status (fix round 3, R1). A pending submit's fate is unknown, so it is said apart.
function dropNote(s: VoiceState): string | null {
  const n = s.held.length + s.returning.length + s.appending.length + (s.clearing !== null ? 1 : 0)
  const m = s.sending.length
  const parts = [
    ...(n > 0 ? [`${n} unsent text${n > 1 ? 's' : ''} dropped`] : []),
    ...(m > 0 ? [`${m} text${m > 1 ? 's' : ''} may have been sent`] : []),
  ]
  return parts.length > 0 ? parts.join('; ') : null
}
const forget = (s: VoiceState): VoiceState =>
  ({ ...s, held: [], returning: [], clearing: null, scratching: null, sending: [], appending: [] })

// The add-on stops the helper itself (load timer, protocol errors).
const stopped = (s: VoiceState, note: string): Out => ({
  state: { ...s, voice: 'dead', speakingId: null, startedAt: null, helperState: null, note },
  effects: [{ stopHelper: true }],
})

function voiceOn(s: VoiceState, now: number, helper: 'real' | 'off' | undefined): Out {
  if (live(s)) {
    return none(s)
  }
  // M4: a clear that never answered does not outlive a fresh start. Its result, if it ever comes, is no longer
  // pending and changes nothing (fix round 2: matched by id only); the note says to check the box.
  const fresh = { ...s, lastSeq: 0, micError: null, helperState: null, speakingId: null, badLines: 0, clearing: null,
    scratching: null, note: s.clearing !== null ? 'the last « send it » did not finish: check the box' : null }
  // D14: no helper only in test mode; the flag is ignored anywhere else.
  if (helper === 'off' && s.testMode) {
    return none({ ...fresh, voice: 'on', startedAt: null })
  }
  return { state: { ...fresh, voice: 'starting', startedAt: now }, effects: [{ startHelper: true }] }
}

function voiceOff(s: VoiceState, box: string): Out {
  if (s.voice === 'off') {
    return none(s)
  }
  // Held utterances: dropped while a dialog is open (row 69); kept while a clear is pending (M1: they land once it
  // answered, like any held text); otherwise appended now. Kept box text (`returning`) is not dropped by /voice off.
  // `clearing` is kept, so a clear that went through before the off still submits (D15, review S7).
  let out = none(s)
  let note: string | null = null
  if (s.dialogOpen) {
    if (s.held.length > 0) {
      note = `${s.held.length} held utterance${s.held.length > 1 ? 's' : ''} dropped`
      out = none({ ...s, held: [] })
    }
  } else if (!boxBusy(s)) {
    out = append(s, box, '')
  }
  return {
    state: { ...out.state, voice: 'off', speakingId: null, startedAt: null, helperState: null, micError: null, note },
    effects: [...out.effects, ...(live(s) ? [{ stopHelper: true as const }] : [])],
  }
}

function session(s: VoiceState, status: string, waitingFor: string | null | undefined, box: string): Out {
  if (status === 'waiting') {
    // Any waitingFor value counts as a dialog; only the permission prompt is announced, once per wait.
    const t = { ...s, dialogOpen: true }
    if (waitingFor === PERMISSION && !s.permissionAnnounced && s.voice === 'on') {
      const out = speak(t, 'Permission needed', false)
      return { state: { ...out.state, permissionAnnounced: true }, effects: out.effects }
    }
    return none(t)
  }
  const t = { ...s, dialogOpen: false, permissionAnnounced: false }
  // Held text is retried on every status but waiting, never while a clear is pending.
  return boxBusy(t) ? none(t) : append(t, box, '')
}

function line(s: VoiceState, e: HelperLine, box: string, cfg: Cfg): Out {
  if (!live(s)) {
    return none(s)
  }
  switch (e.ev) {
    case 'ready':
      // M6: accepted only while starting; a second ready (outside the protocol) cannot reset lastSeq.
      return s.voice === 'starting' ? none({ ...s, voice: 'on', startedAt: null, lastSeq: 0, micError: null }) : none(s)
    case 'state':
      if (!(HELPER_STATES as readonly string[]).includes(e.state)) {
        return none(s)
      }
      return none({ ...s, helperState: e.state as VoiceState['helperState'], note: e.state === 'moved' ? null : s.note })
    case 'mic':
      return e.ok === true ? none({ ...s, micError: null }) : none(s)
    case 'spoke': {
      const own = s.speakingId !== null && e.id === s.speakingId
      return none({ ...s, speakingId: own ? null : s.speakingId, note: e.ok === false ? "can't speak" : s.note })
    }
    case 'error': {
      if (e.code === 'no_mic' || e.code === 'mic_silent') {
        return none({ ...s, micError: e.code })
      }
      const said = `${e.code}${e.detail ? ': ' + e.detail : ''}`
      return none({ ...s, note: NOT_FATAL_CODES.has(e.code) ? said : `${said}; ${logTail(cfg)}` })
    }
    case 'text':
    case 'cmd': {
      if (s.voice !== 'on' || !Number.isInteger(e.seq) || e.seq <= s.lastSeq) {
        return none(s)
      }
      const t = { ...s, lastSeq: e.seq }
      return e.ev === 'text' ? heard(t, e.text, box) : command(t, e.name, box, cfg)
    }
    default:
      return none(s)
  }
}

function heard(s: VoiceState, text: string, box: string): Out {
  const t = typeof text === 'string' ? text.trim() : ''
  if (t === '') {
    return none(s)
  }
  // While a dialog is open, or a clear is pending, heard text is held (it must not land in the dialog, and must
  // neither join the submit nor be wiped by the clear).
  if (s.dialogOpen || boxBusy(s)) {
    return none({ ...s, held: [...s.held, t + ' '] })
  }
  return append(s, box, t + ' ')
}

function command(s: VoiceState, name: string, box: string, cfg: Cfg): Out {
  // Clause 3: no command acts while a dialog is open. One send at a time: nothing acts while its clear is pending,
  // and that is said (M4), not silent.
  if (s.dialogOpen) {
    return none(s)
  }
  if (s.clearing !== null) {
    return nothing(s, 'not done: the last « send it » is still clearing the box')
  }
  // Fix round 2: likewise while « scratch that » is clearing, so a box read before the scratch landed is never sent.
  if (s.scratching !== null) {
    return nothing(s, 'not done: « scratch that » is still clearing the box')
  }
  const id = s.nextId
  switch (name) {
    case 'send': {
      const text = box.trimEnd()
      if (text.trim() === '') {
        return nothing(s, 'nothing to send')
      }
      // D21. String.search ignores lastIndex, so a /g form cannot make this check stateful.
      if (cfg.pasteForms.some((f) => box.search(f) >= 0)) {
        return nothing(s, 'press Enter: the box holds a paste')
      }
      if (!cfg.voiceSubmit) {
        return nothing(s, 'press Enter to send')
      }
      // D15: clear first; the submit waits for the clear's result.
      return { state: { ...s, clearing: { id, text }, nextId: id + 1 }, effects: [{ clearBox: 'send', text, id }] }
    }
    case 'scratch':
      return { state: { ...s, held: [], scratching: id, nextId: id + 1 }, effects: [{ clearBox: 'scratch', text: box, id }] }
    case 'readback': {
      const text = dropTrailingPhrase(box, cfg.phrases).trim()
      return text === '' ? { state: s, effects: tell(s, { op: 'tone', name: 'nothing' }) } : speak(s, text, false)
    }
    default:
      return none(s)
  }
}

function scratched(s: VoiceState, box: string, id: number, isFilled: boolean): Out {
  if (s.scratching === null || id !== s.scratching) {
    return none(s)
  }
  const t = { ...s, scratching: null }
  const out = isFilled ? { state: t, effects: tell(t, { op: 'tone', name: 'cleared' }) } : nothing(t, 'not cleared: the box could not be emptied')
  // Text heard while the scratch was clearing was held (boxBusy); it lands now, unless a dialog is open.
  const flush = t.dialogOpen ? none(out.state) : append(out.state, box, '')
  return { state: flush.state, effects: [...out.effects, ...flush.effects] }
}

function cleared(s: VoiceState, box: string, id: number, isFilled: boolean, refusal: string | undefined): Out {
  // Only the result of the pending clear, by id, can lead to a submit. Any other result (a clear abandoned by
  // /voice on or a session end, a duplicate) changes nothing (fix round 2, N2).
  if (s.clearing === null || id !== s.clearing.id) {
    return none(s)
  }
  const sent = s.clearing.text
  const t = { ...s, clearing: null }
  if (!isFilled) {
    return nothing(t, refusal === 'dialog' ? 'not sent: a dialog is open, the text is still in the box'
      : refusal === 'unanswered' ? 'not sent; the text may be gone from the box'
      // S3: register.ts read the box again before the clear and found it changed; nothing was cleared
      : refusal === 'changed' ? 'not sent: the box changed; send again or press Enter'
      : 'not sent: the clear was refused')
  }
  // Clause 3: a dialog opened between the clear and its result: the text is kept (M2), never submitted into it.
  if (t.dialogOpen) {
    return putBack(t, box, sent, 'not sent: a dialog opened; the text returns to the box when it closes')
  }
  const sid = t.nextId
  return {
    state: { ...t, sending: [...t.sending, { id: sid, text: sent }], nextId: sid + 1, note: null },
    effects: [{ submit: sent, id: sid }, ...tell(t, { op: 'tone', name: 'sent' })],
  }
}

export function statusText(s: VoiceState): string {
  const mic = s.micError ? MIC_TEXT[s.micError] : null
  const main =
    s.voice === 'off' ? 'voice off'
    : s.helperState === 'moved' ? 'voice moved to another session'
    : s.voice === 'dead' ? (mic ? `voice stopped: ${mic}` : 'voice stopped')
    : mic ?? (s.voice === 'starting' ? 'voice starting' : s.helperState ?? 'voice on')
  const parts = [main]
  if (s.held.length > 0) parts.push(`${s.held.length} held`)
  if (s.returning.length > 0) parts.push(`${s.returning.length} unsent text${s.returning.length > 1 ? 's' : ''} kept`)
  if (s.sending.length > 0) parts.push('sending')
  if (s.note) parts.push(s.note)
  if (!s.versionChecked) parts.push('not checked on this version')
  return (s.testMode ? 'TEST MODE · ' : '') + parts.join(' · ')
}
