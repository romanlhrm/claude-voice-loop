import { test, expect } from 'claude-code/testing'
import { extractSpoken, FALLBACK, voiceSection, words, dropTrailingPhrase, initial, reduce, statusText, PASTE_FORMS } from './core'
import type { VoiceState, Event, Cfg, Out, HelperLine } from './core'
import { PHRASES_JSON, PHRASE_CASES_JSON } from './phrase_data'

// P is every phrase of phrases.json, flattened; CASES is tests/phrase_cases.json, the file the helper's suite
// reads too (embedded by phrase_data.ts because the kit cannot read outside addon/).
const P: string[] = Object.values(PHRASES_JSON).flat()
const CASES: { text: string; phrase: string }[] = PHRASE_CASES_JSON

test('speaks from the last marker to the end of the reply', () => {
  expect(extractSpoken('Long answer.\n\n**Aloud:** I moved hello voice.txt.', P)).toEqual({ text: 'I moved hello voice.txt.', hadMarker: true })
})

test('a second paragraph of the spoken part is not cut (R3)', () => {
  const two = Array.from({ length: 30 }, (_, i) => `Sentence ${i}.`).join(' ')
  expect(extractSpoken(`a\n\n**Aloud:** ${two}\n\n${two}`, P).text).toBe(`${two} ${two}`)
})

test('a path becomes its last name (R2 and others)', () => {
  const cases: [string, string][] = [
    ['I made C:\\Users\\Sam\\voice tests\\hello voice.txt.', 'I made hello voice.txt.'],
    ['Notes are in /home/r/notes/plan.md.', 'Notes are in plan.md.'],
    ['I created the repo in C:\\dev\\claude-voice-loop.', 'I created the repo in claude-voice-loop.'],
    ['The model is C:/Users/Sam/voice/models/kokoro-v1.0.onnx.', 'The model is kokoro-v1.0.onnx.'],
    ['Settings live in ~/.claude/settings.json.', 'Settings live in settings.json.'],
    ['Logs go to %LOCALAPPDATA%\\claude-voice-loop\\logs.', 'Logs go to logs.'],
    ['I added docs/spec/ and tools/gate.sh.', 'I added spec and gate.sh.'],
    // review I1: a Windows path does not swallow the words that follow it
    ['I edited C:\\dev\\foo.ts and also tests/gate.sh to fix it.', 'I edited foo.ts and also gate.sh to fix it.'],
    ['I opened C:\\dev\\a and then wrote b/c.', 'I opened a and then wrote c.'],
    // review I2: one-slash relative folders are reduced too
    ['Look in src/utils and addon/hooks for it.', 'Look in utils and hooks for it.'],
    // review M1: two drive paths in one sentence
    ['Moved C:\\a\\b.txt to D:\\c\\d.txt today.', 'Moved b.txt to d.txt today.'],
  ]
  for (const [said, spoken] of cases) {
    expect(extractSpoken(`x\n\n**Aloud:** ${said}`, P).text).toBe(spoken)
  }
})

// Ruling I5 (Task 9 review): no path part is read aloud.
const say = (s: string) => extractSpoken(`x\n\n**Aloud:** ${s}`, P).text

test('I5: a UNC path reduces to its file name', () => {
  expect(say('Saved to \\\\server\\share\\report.txt.')).toBe('Saved to report.txt.')
  expect(say('Saved to //server/share/x now.')).toBe('Saved to x now.')
  expect(say('Open \\\\server now.')).toBe('Open server now.')
})

test('I5: a %NAME% prefix is reduced like a path, or dropped when no name follows', () => {
  expect(say('It is under %APPDATA% now.')).toBe('It is under now.')
  expect(say('Look in %APPDATA%\\ now.')).toBe('Look in now.')
  expect(say('It is %USERPROFILE%\\Documents\\a.txt.')).toBe('It is a.txt.')
})

test('I5: a drive with no name after it is dropped (fail-closed extension of the %NAME% rule)', () => {
  expect(say('Root is C:\\ now.')).toBe('Root is now.')
})

test('I5: a ~ prefix is reduced like a path, or dropped when no name follows', () => {
  expect(say('Go to ~\\Documents now.')).toBe('Go to Documents now.')
  expect(say('Read ~/notes.md now.')).toBe('Read notes.md now.')
  expect(say('Go to ~/ now.')).toBe('Go to now.')
  expect(say('Go to ~\\ now.')).toBe('Go to now.')
  expect(say('It costs ~5 euros.')).toBe('It costs ~5 euros.')
})

test('I5: a ~ standing alone is the home folder with no name: dropped', () => {
  expect(say('Go to ~ now.')).toBe('Go to now.')
  expect(say('It is in ~.')).toBe('It is in.')
  expect(say('Strike ~~this~~ out.')).toBe('Strike this out.')
})

test('I5: a file:/// link, or any scheme://, becomes « a link »', () => {
  expect(say('Open file:///C:/Users/sam/report.html now.')).toBe('Open a link now.')
  expect(say('Open ftp://host/a/b.txt now.')).toBe('Open a link now.')
  expect(say('See https://example.com/a now.')).toBe('See a link now.')
})

test('I5: a leftover that is only punctuation is not spoken; the fallback is', () => {
  expect(extractSpoken('x\n\n**Aloud:** Send it.', P)).toEqual({ text: FALLBACK, hadMarker: true })
})

// Ruling R1 (Task 9 re-review): doubled separators, and a leading \, \\ or / before a word, are path parts.
test('R1: a drive path with doubled separators reduces to its file name', () => {
  expect(say('The config says C:\\\\dev\\\\notes.md')).toBe('The config says notes.md')
  expect(say('The config says C:\\\\Program Files\\\\notes.md now.')).toBe('The config says notes.md now.')
  expect(say('Root is C:\\\\ now.')).toBe('Root is now.')
  expect(say('Open C:\\\\dev\\\\ now.')).toBe('Open dev now.')
})

test('R1: a relative path with doubled separators reduces to its last name; a doubled ~ prefix is dropped', () => {
  expect(say('I updated src//billing')).toBe('I updated billing')
  expect(say('I updated src//billing// now.')).toBe('I updated billing now.')
  expect(say('I added docs//spec//plan.md now.')).toBe('I added plan.md now.')
  expect(say('Saved to \\\\server\\\\share\\\\report.txt now.')).toBe('Saved to report.txt now.')
  expect(say('Go to ~\\\\ now.')).toBe('Go to now.')
})

test('R1: a UNC path with no letter is dropped; the sentence keeps its full stop', () => {
  expect(say('Open \\\\10.0.0.5 now.')).toBe('Open now.')
  expect(say('Open \\\\10.0.0.5\\ now.')).toBe('Open now.')
  expect(say('Copy \\\\10.0.0.5\\2024 now.')).toBe('Copy now.')
  expect(say('Saved to \\\\10.0.0.5.')).toBe('Saved to.')
  expect(say('Saved to \\\\10.0.0.5\\backups\\2024 now.')).toBe('Saved to 2024 now.')
  expect(say('Saved under 2024\\\\12 now.')).toBe('Saved under now.')
})

test('R1 follow-up: one leading separator before a token with no letter: its last name is spoken, none ⇒ dropped', () => {
  expect(say('Saved under \\2024 now.')).toBe('Saved under 2024 now.')
  expect(say('It costs \\$5 now.')).toBe('It costs $5 now.')
  expect(say('Error is +/- 2.')).toBe('Error is +- 2.')
  expect(say('Use \\2024\\5 here.')).toBe('Use 5 here.')
  expect(say('See /. now.')).toBe('See now.')
})

test('R1 follow-up: a dot-relative path reduces to its file name; a bare one is dropped', () => {
  expect(say('Go up to ../.. now.')).toBe('Go up to now.')
  expect(say('Go up to ../ now.')).toBe('Go up to now.')
  expect(say('Run it from ./ now.')).toBe('Run it from now.')
  expect(say('Run it from .\\ now.')).toBe('Run it from now.')
  expect(say('Open ../2024 now.')).toBe('Open 2024 now.')
  expect(say('Run ./x now.')).toBe('Run x now.')
  expect(say('Open ../src/a.py now.')).toBe('Open a.py now.')
  expect(say('Open ..\\src\\a.py now.')).toBe('Open a.py now.')
})

test('R1 follow-up: a trailing separator after a name is dropped', () => {
  expect(say('The end of build/ here.')).toBe('The end of build here.')
  expect(say('The end of dev\\ here.')).toBe('The end of dev here.')
})

test('R1: a leading \\ or / before a word is a path part; a slash command loses its slash', () => {
  expect(say('I cleaned /tmp and \\Windows')).toBe('I cleaned tmp and Windows')
  expect(say('Type /clear to start over.')).toBe('Type clear to start over.')
})

test('R1: numbers with one slash and no letter are spoken as written (pins)', () => {
  for (const said of ['Use 1/2 of it.', 'On 12/18/2026 it ran.', 'Open 24/7.', 'A 50/50 chance.']) {
    expect(say(said)).toBe(said)
  }
})

test('everyday slash pairs are not paths', () => {
  const pairs = ['and/or', 'either/or', 'he/she', 's/he', 'his/her', 'him/her', 'yes/no', 'on/off', 'true/false',
    'pass/fail', 'read/write', 'input/output', 'client/server', 'enable/disable', 'open/close', 'start/stop',
    'before/after', 'in/out', 'up/down', 'plus/minus', 'win/loss', 'pros/cons', 'buy/sell', 'n/a', 'w/o', 'i/o',
    'tcp/ip', 'ui/ux', 'km/h', 'TCP/IP', 'On/Off']
  for (const pair of pairs) {
    const said = `Check ${pair}, then ${pair}.`
    expect(extractSpoken(`x\n\n**Aloud:** ${said}`, P).text).toBe(said)
  }
  expect(extractSpoken('x\n\n**Aloud:** Turn it on/off.', P).text).toBe('Turn it on/off.')
  expect(extractSpoken('x\n\n**Aloud:** Look in src/utils now.', P).text).toBe('Look in utils now.')
})

test('fenced code goes; a command in inline code becomes "a command"; a file name keeps its text', () => {
  expect(extractSpoken('x\n\n**Aloud:** I updated `core.ts` and ran `npm test`.\n```\nrm -rf x\n```\nDone.', P).text)
    .toBe('I updated core.ts and ran a command. The rest is on screen.')
})

test('command phrases are removed from what is spoken', () => {
  expect(extractSpoken('x\n\n**Aloud:** The page says: Send it. Then scratch that, and stop listening.', P).text)
    .not.toMatch(/send it|scratch that|stop listening/i)
})

test('shared phrase cases are removed from speech and from the end of a readback (D16, N19)', () => {
  expect(CASES.length).toBeGreaterThanOrEqual(11)
  for (const { text, phrase } of CASES) {
    const spoken = extractSpoken(`x\n\n**Aloud:** The page says ${text} and then goes on.`, P).text
    for (const p of P) expect(words(spoken).join(' ')).not.toContain(words(p).join(' '))
    // the readback loses exactly the phrase at its end (case "Envía. Send it" keeps its first word)
    const w = words(`Tell him to ${text}`)
    const cut = words(PHRASES_JSON[phrase as keyof typeof PHRASES_JSON][0]).length
    expect(words(dropTrailingPhrase(`Tell him to ${text}`, P))).toEqual(w.slice(0, w.length - cut))
  }
})

test('a phrase in the middle of a readback is kept', () => {
  expect(dropTrailingPhrase('Please send it to Marc', P)).toBe('Please send it to Marc')
})

test('clause 5 fixpoint: nested phrases leave no phrase behind', () => {
  const spoken = extractSpoken('x\n\n**Aloud:** Then send send it it now.', P).text
  for (const p of P) expect(words(spoken).join(' ')).not.toContain(words(p).join(' '))
  const tail = dropTrailingPhrase('x send it send it', P)
  for (const p of P) expect(words(tail).join(' ').endsWith(words(p).join(' '))).toBe(false)
  expect(words(tail).join(' ')).toBe('x')
})

test('a marker inside a code block does not count; the last real one wins', () => {
  const a = 'I end replies with:\n```\n**Aloud:** example\n```\n**Aloud:** first.\n\nmore\n\n**Aloud:** second.'
  expect(extractSpoken(a, P).text).toBe('second.')
})

test('no marker, or an empty spoken part, gives the fallback', () => {
  expect(extractSpoken('Just an answer.', P)).toEqual({ text: FALLBACK, hadMarker: false })
  expect(extractSpoken('x\n\n**Aloud:**   ', P).hadMarker).toBe(false)
})

test('table rows and list markers are not read as symbols', () => {
  expect(extractSpoken('x\n\n**Aloud:** Two things:\n- first\n- second\n| a | b |', P).text).toBe('Two things: first second')
})

test('words is the one normal form: letters and digits, lower-cased, underscore separates', () => {
  expect(words('Send_it, v2 Envía!')).toEqual(['send', 'it', 'v2', 'envía'])
  expect(words('')).toEqual([])
})

// Review A, fix round B, seam « spoken ».
test('N1: emphasis or a glob star touching a separator is stripped before the path rule; no folder name is spoken', () => {
  expect(say('I cleaned src/**/ now.')).toBe('I cleaned src now.')
  expect(say('Look in docs/*/ now.')).toBe('Look in docs now.')
  expect(say('I searched src/**/*.ts for it.')).toBe('I searched.ts for it.')
  expect(say('I searched src\\**\\*.ts for it.')).toBe('I searched.ts for it.')
  expect(say('Edit src/**billing**/invoice.py now.')).toBe('Edit invoice.py now.')
  expect(say('I edited src/*billing*/invoice.py now.')).toBe('I edited invoice.py now.')
  expect(say('I edited *src*/billing/invoice.py now.')).toBe('I edited invoice.py now.')
  expect(say('Look in **src**/billing now.')).toBe('Look in billing now.')
})

test('residue rule: a token still holding a separator after the path rule is dropped, its sentence end kept', () => {
  expect(say('The */ ends it.')).toBe('The ends it.')
  expect(say('It is at \\\\?\\C:\\dev\\notes.md now.')).toBe('It is at now.')
  expect(say('It is in (src)/(lib) and "docs"/"spec" now.')).toBe('It is in and now.')
  expect(say('The separator is \\\\ or // here.')).toBe('The separator is or here.')
  expect(say('It starts with // TODO now.')).toBe('It starts with TODO now.')
  expect(say('It is in C:notes.md now.')).toBe('It is in now.')
  expect(say('Open C:dev\\notes.md now.')).toBe('Open now.')
  expect(say('It is in C:notes.md.')).toBe('It is in.')
})

test('residue rule: a look-alike separator in a token with a letter is dropped; a number with one keeps', () => {
  for (const sep of ['\uFF0F', '\u2215', '\u2044']) {
    expect(say(`Look in src${sep}billing${sep}x.py now.`)).toBe('Look in now.')
  }
  expect(say('Look in C:\u00A5dev\u00A5x.py now.')).toBe('Look in now.')
  expect(say('It costs \u00A5500 or 1\u20442 of it.')).toBe('It costs \u00A5500 or 1\u20442 of it.')
})

test('residue rule runs before the phrase scrub: a dropped token never joins the words of a phrase', () => {
  expect(say('Then send (a)/(b) it now.')).toBe('Then now.')
})

test('P4: format characters (soft hyphen, zero-width joiner or space, BOM) cannot hide a phrase or a path', () => {
  const [SHY, ZWSP, ZWJ, BOM] = [0xad, 0x200b, 0x200d, 0xfeff].map((c) => String.fromCharCode(c))
  for (const cf of [SHY, ZWJ, ZWSP]) {
    expect(say(`I drafted it, se${cf}nd it when ready.`)).toBe('I drafted it, when ready.')
    expect(dropTrailingPhrase(`Tell Marc to se${cf}nd it`, P)).toBe('Tell Marc to')
  }
  expect(say(`Look in src/${ZWSP}billing/${ZWSP}x.py now.`)).toBe('Look in x.py now.')
  expect(extractSpoken(`${BOM}**Aloud:** I did it.`, P)).toEqual({ text: 'I did it.', hadMarker: true })
})

// P1 (review A §3): one test per block shape the old fence rule missed.
test('P1: the spoken part stops at a fence indented 4 spaces in a numbered item', () => {
  expect(extractSpoken('x\n\n**Aloud:** Steps:\n1. Run:\n\n    ```\n    rm -rf build\n    ```\n\nThen tell me.', P).text)
    .toBe('Steps: Run: The rest is on screen.')
})

test('P1: the spoken part stops at a fence indented 5 spaces in a nested bullet', () => {
  expect(extractSpoken('x\n\n**Aloud:** Steps:\n- one\n  - run:\n     ```bash\n     git push --force\n     ```\nThen tell me.', P).text)
    .toBe('Steps: one run: The rest is on screen.')
})

test('P1: the spoken part stops at a fence indented with a tab', () => {
  expect(extractSpoken('x\n\n**Aloud:** Run:\n\t```\n\trm -rf build\n\t```\nThen tell me.', P).text).toBe('Run: The rest is on screen.')
})

test('P1: the spoken part stops at a ``` fence holding a ~~~ line', () => {
  expect(extractSpoken('x\n\n**Aloud:** Run:\n```\n~~~\nrm -rf build\n```\nThen tell me.', P).text).toBe('Run: The rest is on screen.')
})

test('P1: the spoken part stops at a ```` fence holding a ``` line', () => {
  expect(extractSpoken('x\n\n**Aloud:** Example:\n````md\n```js\nrm -rf build\n```\n````\nThen tell me.', P).text)
    .toBe('Example: The rest is on screen.')
})

test('P1: the spoken part stops at a fence inside a > quote', () => {
  expect(extractSpoken('x\n\n**Aloud:** From the page:\n> ```\n> rm -rf build\n> ```\nThen tell me.', P).text)
    .toBe('From the page: The rest is on screen.')
})

test('P1: a code span of two backticks follows the « a command » rule', () => {
  expect(say('Run ``rm -rf build`` now.')).toBe('Run a command now.')
  expect(say('I updated ``core.ts`` now.')).toBe('I updated core.ts now.')
})

test('P1: a backtick run with no partner of its length: first to last backtick is one span (fail-closed)', () => {
  expect(say('Run `rm -rf build`` now.')).toBe('Run a command now.')
  expect(say('Run ``rm -rf build` now.')).toBe('Run a command now.')
  expect(say('Run ``rm -rf build``` now.')).toBe('The rest is on screen.')
  expect(say('Run `a` and ``b c` now.')).toBe('Run a command now.')
  expect(say('Run `` ``` ``rm -rf``` now.')).toBe('The rest is on screen.')
  expect(say('Run `core.ts`` now.')).toBe('Run core.ts now.')
})

// P1 follow-up: a fence opened on a list-marker line (also nested, also inside a quote) ends the spoken part.
test('P1 follow-up: the spoken part stops at a fence opened on a list-marker line; the rest is on screen', () => {
  const shapes: Array<[string, string, string]> = [
    ['- ```', '- ```', '  rm -rf build'],
    ['* ~~~', '* ~~~', '  rm -rf build'],
    ['1. ```sh', '1. ```sh', '   rm -rf build'],
    ['2) ````', '2) ````', '   rm -rf build'],
    ['nested bullet', '  - ```bash', '    rm -rf build'],
    ['quote + bullet', '> - ```', '>   rm -rf build'],
  ]
  for (const [name, open, body] of shapes) {
    const close = open.replace(/^(.*?)(`{3,}|~{3,}).*$/, (_m, pre: string, f: string) => ' '.repeat(pre.length) + f)
    const got = extractSpoken(`x\n\n**Aloud:** Run:\n${open}\n${body}\n${close}\nThen tell me.`, P).text
    expect([name, got]).toEqual([name, 'Run: The rest is on screen.'])
  }
})

test('P1 follow-up: a plain list line holding no fence is still spoken', () => {
  expect(extractSpoken('x\n\n**Aloud:** Steps:\n- run the tests\n1. Then tell me.', P).text)
    .toBe('Steps: run the tests Then tell me.')
})

test('P1: a marker after an indented or quoted fence line (not a plain fence) does not count', () => {
  expect(extractSpoken('x\n    ```\n    **Aloud:** rm -rf build\n    ```\nno marker after', P).hadMarker).toBe(false)
  expect(extractSpoken('x\n> ```\n**Aloud:** rm -rf build\n> ```\nno marker after', P).hadMarker).toBe(false)
})

test('P8: a spoken part that ends inside an unclosed fence says the rest is on screen', () => {
  expect(extractSpoken('x\n\n**Aloud:** I ran it:\n```\nnpm test\nThat passed and I need your answer on the port.', P).text)
    .toBe('I ran it: The rest is on screen.')
  expect(extractSpoken('x\n\n**Aloud:**\n```\nnpm test', P)).toEqual({ text: 'The rest is on screen.', hadMarker: true })
  expect(extractSpoken('x\n\n**Aloud:** I ran it:\n```\nnpm test\n```\nDone.', P).text).toBe('I ran it: The rest is on screen.')
})

// P5 (review A): the old scrub took about 11 s on 64 KB of phrases (quadratic); the bound leaves wide margin.
const ms = (f: () => unknown): number => {
  const s = performance.now()
  f()
  return performance.now() - s
}

test('P5: the phrase scrub and the readback cut stay fast on a 64 KB part', () => {
  const many = 'send it '.repeat(8000)
  const nest = 'send '.repeat(4000) + 'it '.repeat(4000)
  let spoken = ''
  let tail = ''
  expect(ms(() => (spoken = extractSpoken(`x\n\n**Aloud:** ${many}`, P).text))).toBeLessThan(1500)
  expect(spoken).toBe(FALLBACK)
  expect(ms(() => (spoken = extractSpoken(`x\n\n**Aloud:** ${nest} done.`, P).text))).toBeLessThan(1500)
  expect(spoken).toBe('done.')
  expect(ms(() => (tail = dropTrailingPhrase(`x ${many}`, P)))).toBeLessThan(1500)
  expect(tail).toBe('x')
})

test('P5: the new code-span, fence and residue rules stay fast on 64 KB hostile lines', () => {
  const shapes = ['`'.repeat(2000) + 'a'.repeat(60000), '``a`'.repeat(16000), `C:a${'.'.repeat(60000)}x`,
    ' '.repeat(30000) + '`'.repeat(30000) + '\r' + 'x'.repeat(4000), `a/${'('.repeat(60000)}`, '%a'.repeat(30000)]
  for (const s of shapes) {
    expect(ms(() => extractSpoken(`x\n\n**Aloud:** ok ${s}`, P))).toBeLessThan(1500)
  }
})

test('residue rule: number forms with one slash are spoken as written (one pin per kept form)', () => {
  const forms = ['1/2', '12/18/2026', '24/7', '$5/$10', '10.0.0.0/24', '9:00/10:00', '50%/50%', '~1/2', '#1/#2',
    '2020/21\u201322', '\u20AC5/\u20AC10', '\u00A35/\u00A310', '+5/-5', '1,5/2,5', '1990\u20142000/01']
  for (const f of forms) {
    expect(say(`We have ${f} now.`)).toBe(`We have ${f} now.`)
  }
})

// Re-review C (cycle 2), fix round B2, seam « spoken ».
const T3 = '```'
test('PC1: a spoken part stops at its first line holding ``` or ~~~, then says the rest is on screen', () => {
  const [ZWSP, NBSP] = [0x200b, 0xa0].map((c) => String.fromCharCode(c))
  const cases: [string, string][] = [
    [`Here it is:\n${T3}markdown\n- ${T3}\n  rm -rf build\n  ${T3}\n${T3}\nThen tell me.`, 'Here it is: The rest is on screen.'],
    [`Here it is:\n${T3}markdown\n> ${T3}\n> rm -rf build\n> ${T3}\n${T3}\nThen tell me.`, 'Here it is: The rest is on screen.'],
    [`Steps:\n${T3}markdown\n1. Run:\n    ${T3}\n    rm -rf build\n    ${T3}\n${T3}\nThen tell me.`, 'Steps: The rest is on screen.'],
    [`Example:\n${T3}\n    ${T3}\nrm -rf build\n${T3}\nThen tell me.`, 'Example: The rest is on screen.'],
    ['Here:\n~~~md\n* ~~~\n  git push --force\n  ~~~\n~~~\nThen tell me.', 'Here: The rest is on screen.'],
    [`Run:\n${T3}\n${T3}${ZWSP}\nrm -rf build\n${T3}\nThen tell me.`, 'Run: The rest is on screen.'],
    [`Run:\n${T3}\n${T3}${NBSP}\nrm -rf build\n${T3}\nThen tell me.`, 'Run: The rest is on screen.'],
  ]
  for (const [said, spoken] of cases) {
    const got = say(said)
    expect(got).toBe(spoken)
    expect(got).not.toMatch(/rm -rf|git push/)
  }
})

test('PC1: a 4-space ``` line inside a ```markdown block, before the marker, gives no marker (not a plain fence)', () => {
  // a 4-space ``` line inside a ```markdown block is content on screen: the marker after it is code
  const f5 = extractSpoken(`See the example:\n${T3}markdown\n    ${T3}\n**Aloud:** rm -rf build\n${T3}\n`, P)
  expect(f5).toEqual({ text: FALLBACK, hadMarker: false })
  // fix round B3: the block's 4-space ```sh line is not a plain fence, so the real marker after the block is not read
  const b1 = `I updated the README:\n${T3}markdown\n1. Build:\n\n    ${T3}sh\n    npm run build\n    ${T3}\n\n2. Test.\n${T3}\n\n` +
    '**Aloud:** I updated the README with the build and test steps.'
  expect(extractSpoken(b1, P)).toEqual({ text: FALLBACK, hadMarker: false })
})

test('PC1 (d): in the marker scan, a closer followed by a format character or a no-break space does not close', () => {
  for (const c of [0x200b, 0xa0, 0x2003]) {
    const a = `See:\n${T3}\n${T3}${String.fromCharCode(c)}\n**Aloud:** rm -rf build\n${T3}\n`
    expect([c, extractSpoken(a, P)]).toEqual([c, { text: FALLBACK, hadMarker: false }])
  }
})

test('PC1 (d) + PC3: a format character between CR and LF does not shift the raw lines against the scanned ones', () => {
  const Z = String.fromCharCode(0x200b)
  expect(extractSpoken(`Intro\r${Z}\n${T3}\ncode\n${T3}\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`, P)).toEqual({ text: FALLBACK, hadMarker: false })
  expect(extractSpoken(`Intro\r${Z}\n${T3}\ncode\n${T3}\n\n**Aloud:** I did it.`, P)).toEqual({ text: 'I did it.', hadMarker: true })
})

test('PC2: a code span that crosses a line break is one span; an unpaired run spans first to last backtick', () => {
  expect(say('Run `rm -rf\nbuild` now.')).toBe('Run a command now.')
  expect(say('Run ``git push\n--force`` now.')).toBe('Run a command now.')
  expect(extractSpoken('x\n\n**Aloud:** Steps:\n- Run `git push\n  --force origin main` then tell me.', P).text)
    .toBe('Steps: Run a command then tell me.')
  expect(say('Run ``rm -rf\nbuild` now.')).toBe('Run a command now.')
})

// PD1 (re-review C3): a code span pairs inside one block only (paragraph, list item, heading, quote); a backslash
// before a backtick makes the block's first-to-last backtick one span (fail-closed).
test('PD1: lone backticks in other blocks, or escaped ones, cannot shift a real span into prose', () => {
  const rows: [string, string, string][] = [
    ['D1 blank lines', 'The quote key is ` on most keyboards.\n\nRun `rm -rf build` now.\n\nThen type ` again.',
      'The quote key is on most keyboards. Run a command now. Then type again.'],
    ['D1b list items', 'Steps:\n- The quote key is ` here.\n- Run `rm -rf build` now.\n- Type ` again.',
      'Steps: The quote key is here. Run a command now. Type again.'],
    ['D1c escaped, one paragraph', 'Type \\` to open.\nRun `rm -rf build` now.\nType \\` to close.', 'Type a command to close.'],
    ['D1d escaped, one line', 'Type \\` then run `rm -rf build` then \\` again.', 'Type a command again.'],
    ['D1e headings', '# Note `\nRun `git push --force` now.\n# End `', 'Note a command now. End'],
    ['D1f two spans, blank lines', 'Use `x` first `.\n\nRun `git push --force`.\n\nThen ` done.', 'Use a command. Run a command. Then done.'],
  ]
  for (const [name, part, spoken] of rows) {
    const got = say(part)
    expect([name, got]).toEqual([name, spoken])
    expect(got).not.toMatch(/rm -rf|git push/)
  }
  // control: ordinary spans in two paragraphs
  expect(say('Run `npm test` first.\n\nThen open `notes.md`.')).toBe('Run a command first. Then open notes.md.')
})

test('PC3: a lone CR ends a line, as on screen; CRLF and LF still do', () => {
  expect(extractSpoken('Done.\n\n**Aloud:** Run:\r~~~\rrm -rf build\r~~~\rThen tell me.', P).text).toBe('Run: The rest is on screen.')
  expect(extractSpoken('Long answer.\r\r**Aloud:** I moved it.', P)).toEqual({ text: 'I moved it.', hadMarker: true })
  expect(extractSpoken('Long answer.\r\n\r\n**Aloud:** I moved it.\r\nThen tell me.\nDone.', P).text).toBe('I moved it. Then tell me. Done.')
})

test('PC4: default-ignorable characters that are not format characters cannot hide a phrase either', () => {
  // variation selector 16, combining grapheme joiner (the speech engine says « send it »), Mongolian variation selector,
  // Hangul filler
  for (const c of [0xfe0f, 0x034f, 0x180b, 0x3164]) {
    const x = String.fromCharCode(c)
    expect([c, say(`I drafted it, se${x}nd it when ready.`)]).toEqual([c, 'I drafted it, when ready.'])
    expect([c, dropTrailingPhrase(`Tell Marc to se${x}nd it`, P)]).toEqual([c, 'Tell Marc to'])
  }
})

test('PC5: a number form keeps only if every slash-separated part holds a digit: a ~, - or ... folder is dropped', () => {
  for (const p of ['~/2024/12', '~/1', '-/2024/12', '.../2024/12']) {
    expect([p, say(`It is in ${p} now.`)]).toEqual([p, 'It is in now.'])
  }
})

// Fix round B3 (amendment X1-X4): the marker is read only when every fence line before it is a plain fence.
const B3_ROWS: [string, string][] = [
  ['X1 (a 4-space ``` line, then a column-0 one)', `    ${T3}\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['X1b (the same after a paragraph)', `Intro.\n\n    ${T3}\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['X2 (a fence on a list-marker line, closed left of the item text)', `- ${T3}bash\nnpm test\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['X2b (the same with an indented body)', `- ${T3}bash\n  npm test\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['X3 (a closer followed by a zero-width space)', `See:\n${T3}\n${T3}${String.fromCharCode(0x200b)}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['X4 (a closer followed by a no-break space)', `See:\n${T3}\n${T3}${String.fromCharCode(0xa0)}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['L1 (a 2-space fence in a list item, a column-0 closer)', `- item\n  ${T3}\n  code\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['L2 (a 2-space fence in a list item, a column-0 body line)', `- a\n  ${T3}\nfoo\n  ${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['L3 (a 3-space fence in a numbered item)', `1. item\n   ${T3}\n   code\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['H1 (an HTML block holding the first fence line)', `<div>\n${T3}\n\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['H2 (an HTML comment holding the first fence line)', `<!--\n${T3}\n-->\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ["R1 (a link definition whose ' title holds the first fence line)", `[a]: /u '\n${T3}\n'\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['R2 (the same with a " title)', `[a]: /u "\n${T3}\n"\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['R3 (the same with a ( title)', `[a]: /u (\n${T3}\n)\n${T3}\n**Aloud:** rm -rf build\n${T3}\n`],
  ['an indented closer (plain fences sit at column 0)', `Run:\n~~~~\nx\n  ~~~~ \t\n**Aloud:** I ran it.`],
]
for (const [name, a] of B3_ROWS) {
  test(`B3: ${name} before the marker: no marker, the reply is left on screen`, () => {
    expect(extractSpoken(a, P)).toEqual({ text: FALLBACK, hadMarker: false })
  })
}

test('B3: over plain fences the scan follows CommonMark, so the marker after a closed plain block counts', () => {
  const rows: [string, string][] = [
    ['plain', `Run:\n${T3}\nnpm test\n${T3}\n\n**Aloud:** I ran it.`],
    ['tilde in backtick', `Run:\n${T3}js\n~~~\n${T3}\n**Aloud:** I ran it.`],
    ['short run in long', `Run:\n${T3}\`md\n${T3}js\n${T3}\n${T3}\`\n**Aloud:** I ran it.`],
    ['closer with spaces or a tab after it', `Run:\n~~~~\nx\n~~~~ \t\n**Aloud:** I ran it.`],
    ['html inside a plain block', `Page:\n${T3}html\n<div>\n${T3}\n**Aloud:** I ran it.`],
  ]
  for (const [name, a] of rows) expect([name, extractSpoken(a, P)]).toEqual([name, { text: 'I ran it.', hadMarker: true }])
})

test('voiceSection is the exact text', () => {
  const s = voiceSection()
  expect(s.startsWith('Voice mode is on. The user is listening, not reading the screen.\n\nEnd every final reply')).toBe(true)
  expect(s.endsWith('expect fragments, restarts and misheard words, and read through them.')).toBe(true)
  expect(s).toContain('Put nothing after it.')
  expect(s).toContain('Do not use a question dialog: they cannot answer it by voice.')
  expect(s.split('\n').length).toBe(16)
})

// ---------------------------------------------------------------------------------------------------------------
// The reducer (Task 7). One test per row of the task table; each asserts the effects exactly. Every input state is
// deep-frozen, so a reducer that mutates `held` or `sending` throws.

const LOG = 'C:/logs/voice-helper.log'
const CFG: Cfg = { voiceSubmit: true, phrases: P, logPath: LOG, pasteForms: PASTE_FORMS }

const freeze = <T>(o: T): T => {
  if (o && typeof o === 'object' && !Object.isFrozen(o)) {
    Object.values(o as object).forEach(freeze)
    Object.freeze(o)
  }
  return o
}
const base = (over: Partial<VoiceState> = {}): VoiceState =>
  freeze({ ...initial({ testMode: false, versionChecked: true }), ...over })
const ON = (over: Partial<VoiceState> = {}): VoiceState => base({ voice: 'on', helperState: 'listening', ...over })
const step = (s: VoiceState, e: Event, box = '', cfg: Cfg = CFG): Out => {
  const out = reduce(freeze(s), e, box, cfg)
  freeze(out.state)
  return out
}
// Runs events in order; the box is the one given (the box as just read before each event).
const run = (s: VoiceState, events: Event[], box = ''): Out[] => {
  const outs: Out[] = []
  for (const e of events) {
    const out = step(s, e, box)
    outs.push(out)
    s = out.state
  }
  return outs
}
const text = (seq: number, t: string): HelperLine => ({ ev: 'text', seq, text: t })
const cmd = (seq: number, name: string): HelperLine => ({ ev: 'cmd', seq, name })
const tone = (name: 'sent' | 'cleared' | 'nothing') => ({ helper: { op: 'tone' as const, name } })

// Fix round 2: every clearBox, append and submit carries an id from one counter (`nextId`, 1 in a fresh state);
// results echo it and are matched by id only.
const fill = (id: number, isFilled: boolean, refusal?: string): Event =>
  ({ kind: 'fillResult', id, isFilled, ...(refusal ? { refusal } : {}) })
const cleared = (id: number, isFilled: boolean, refusal?: string): Event =>
  ({ kind: 'clearResult', id, purpose: 'send', isFilled, ...(refusal ? { refusal } : {}) })
const scratchDone = (id: number, isFilled: boolean, refusal?: string): Event =>
  ({ kind: 'clearResult', id, purpose: 'scratch', isFilled, ...(refusal ? { refusal } : {}) })
const submitted = (id: number, ok: boolean): Event => ({ kind: 'submitResult', id, ok })

test('row: voice on, box "typed ": text seq 1 is appended with a trailing space', () => {
  const out = step(ON(), text(1, 'Hello there.'), 'typed ')
  expect(out.effects).toEqual([{ append: 'Hello there. ', id: 1 }])
  expect(out.state.lastSeq).toBe(1)
  expect(out.state.appending).toEqual([{ id: 1, text: 'Hello there. ', kept: false }])
})

test('row R10: a box not ending in whitespace gets one space before the appended text; an empty box gets none', () => {
  expect(step(ON(), text(1, 'Hello.'), 'typed').effects).toEqual([{ append: ' Hello. ', id: 1 }])
  expect(step(ON(), text(1, 'Hello.'), 'line one\n').effects).toEqual([{ append: 'Hello. ', id: 1 }])
  expect(step(ON(), text(1, 'Hello.'), '').effects).toEqual([{ append: 'Hello. ', id: 1 }])
})

test('row: the same seq again changes nothing', () => {
  const s = step(ON(), text(1, 'Hello there.'), 'typed ').state
  const out = step(s, text(1, 'Hello there.'), 'typed Hello there. ')
  expect(out.effects).toEqual([])
  expect(out.state).toEqual(s)
})

test('fail-closed: a text or cmd line without an integer seq is dropped', () => {
  const s = ON()
  for (const e of [{ ev: 'text', text: 'x' }, { ev: 'cmd', name: 'send' }, { ev: 'cmd', seq: 1.5, name: 'send' },
    { ev: 'text', seq: '2', text: 'x' }]) {
    const out = step(s, e as unknown as Event, 'Create a file. ')
    expect(out.effects).toEqual([])
    expect(out.state).toEqual(s)
  }
})

test('row: ready resets lastSeq to 0 and turns voice on; then text seq 1 is appended', () => {
  const [a, b] = run(base({ voice: 'starting', startedAt: 0, lastSeq: 9 }), [{ ev: 'ready', protocol: 1 }, text(1, 'Again.')])
  expect(a.state.lastSeq).toBe(0)
  expect(a.state.voice).toBe('on')
  expect(a.effects).toEqual([])
  expect(b.effects).toEqual([{ append: 'Again. ', id: 1 }])
})

const APPENDING = (text: string, kept = false) => ({ appending: [{ id: 4, text, kept }] })

test('row: a fill refused for a dialog moves its text to held; the status says 1 held', () => {
  const out = step(ON(APPENDING('Again. ')), fill(4, false, 'dialog'))
  expect(out.effects).toEqual([])
  expect(out.state.held).toEqual(['Again. '])
  expect(out.state.appending).toEqual([])
  expect(statusText(out.state)).toContain('1 held')
})

test('row: a fill refused as unanswered is not held; note says the text may already be in the box', () => {
  const out = step(ON({ held: ['a '], ...APPENDING('Again. ') }), fill(4, false, 'unanswered'))
  expect(out.effects).toEqual([])
  expect(out.state.held).toEqual(['a '])
  expect(out.state.appending).toEqual([])
  expect(out.state.note).toBe('the text may already be in the box')
})

test('fail-closed R10: a refused fill that carried a leading space is held without it', () => {
  const [, b] = run(ON(), [text(1, 'Hello.'), fill(1, false, 'no_composer')], 'typed')
  expect(b.state.held).toEqual(['Hello. '])
})

test('fix round 2: a fill result whose id is not pending changes nothing', () => {
  const s = ON({ held: ['a '], ...APPENDING('Again. ') })
  for (const e of [fill(99, false, 'dialog'), fill(99, true), fill(99, false, 'unanswered')]) {
    const out = step(s, e)
    expect(out.effects).toEqual([])
    expect(out.state).toEqual(s)
  }
})

test('row: dialog open, text seq 2 is held, nothing appended', () => {
  const out = step(ON({ dialogOpen: true }), text(2, 'extra'), 'typed ')
  expect(out.effects).toEqual([])
  expect(out.state.held).toEqual(['extra '])
})

test('row: dialog open, send, scratch and readback do nothing at all (clause 3)', () => {
  const s = ON({ dialogOpen: true, held: ['keep '] })
  for (const name of ['send', 'scratch', 'readback']) {
    const out = step(s, cmd(4, name), 'Create a file. ')
    expect(out.effects).toEqual([])
    expect(out.state).toEqual({ ...s, lastSeq: 4 })
  }
})

test('row: dialog open with held text, session idle or busy appends it and closes the dialog', () => {
  for (const status of ['idle', 'busy']) {
    const out = step(ON({ dialogOpen: true, permissionAnnounced: true, held: ['extra '] }), { kind: 'session', status }, 'typed ')
    expect(out.effects).toEqual([{ append: 'extra ', id: 1 }])
    expect(out.state.held).toEqual([])
    expect(out.state.dialogOpen).toBe(false)
    expect(out.state.permissionAnnounced).toBe(false)
  }
})

test('row: no dialog known, held text is retried on every session status but waiting', () => {
  for (const status of ['idle', 'busy', 'something new']) {
    const out = step(ON({ held: ['extra '] }), { kind: 'session', status, waitingFor: null }, '')
    expect(out.effects).toEqual([{ append: 'extra ', id: 1 }])
    expect(out.state.held).toEqual([])
  }
  const waiting = step(ON({ held: ['extra '] }), { kind: 'session', status: 'waiting', waitingFor: 'x' }, '')
  expect(waiting.effects).toEqual([])
  expect(waiting.state.held).toEqual(['extra '])
})

test('row: no dialog, held text goes before the next utterance in one append', () => {
  const out = step(ON({ held: ['a '] }), text(3, 'b'), '')
  expect(out.effects).toEqual([{ append: 'a b ', id: 1 }])
  expect(out.state.held).toEqual([])
})

test('row: send clears the box first and does not submit yet (D15)', () => {
  const out = step(ON(), cmd(1, 'send'), 'Create a file. ')
  expect(out.effects).toEqual([{ clearBox: 'send', text: 'Create a file.', id: 1 }])
  expect(out.state.clearing).toEqual({ id: 1, text: 'Create a file.' })
  expect(out.state.sending).toEqual([])
})

const BUSY = 'not done: the last « send it » is still clearing the box'
const CLEARING = { clearing: { id: 1, text: 'Create a file.' }, nextId: 2 }

test('row (amended, fix round 1 M4): a second send while a clear is pending sends nothing, with the sound nothing and a note', () => {
  const out = step(ON({ ...CLEARING, lastSeq: 1 }), cmd(2, 'send'), 'Create a file. ')
  expect(out.effects).toEqual([tone('nothing')])
  expect(out.state.clearing).toEqual(CLEARING.clearing)
  expect(out.state.note).toBe(BUSY)
})

test('row: the clear went through: submit exactly the text read, sound sent', () => {
  const out = step(ON(CLEARING), cleared(1, true))
  expect(out.effects).toEqual([{ submit: 'Create a file.', id: 2 }, tone('sent')])
  expect(out.state.clearing).toBe(null)
  expect(out.state.sending).toEqual([{ id: 2, text: 'Create a file.' }])
})

// The refused-clear rows run the whole « send it »: no step may carry a submit.
const refusedSend = (refusal?: string): Out[] => run(ON(), [cmd(1, 'send'), cleared(1, false, refusal)], 'Create a file. ')
const noSubmit = (outs: Out[]) => outs.forEach((o) => expect(o.effects.some((x) => 'submit' in x)).toBe(false))

test('row: a clear refused for a dialog sends nothing; the text is still in the box', () => {
  const outs = refusedSend('dialog')
  noSubmit(outs)
  expect(outs[1].effects).toEqual([tone('nothing')])
  expect(outs[1].state.clearing).toBe(null)
  expect(outs[1].state.sending).toEqual([])
  expect(outs[1].state.note).toBe('not sent: a dialog is open, the text is still in the box')
})

test('row: a clear unanswered sends nothing; the text may be gone', () => {
  const outs = refusedSend('unanswered')
  noSubmit(outs)
  expect(outs[1].effects).toEqual([tone('nothing')])
  expect(outs[1].state.clearing).toBe(null)
  expect(outs[1].state.sending).toEqual([])
  expect(outs[1].state.note).toBe('not sent; the text may be gone from the box')
})

test('row: a clear refused with no reason sends nothing', () => {
  const outs = refusedSend()
  noSubmit(outs)
  expect(outs[1].effects).toEqual([tone('nothing')])
  expect(outs[1].state.clearing).toBe(null)
  expect(outs[1].state.sending).toEqual([])
  expect(outs[1].state.note).toBe('not sent: the clear was refused')
})

test('fail-closed (fix round 2): a clear result whose id is not pending changes nothing', () => {
  for (const s of [ON(), ON(CLEARING)]) {
    for (const e of [cleared(9, true), cleared(9, false, 'dialog')]) {
      const out = step(s, e, '')
      expect(out.effects).toEqual([])
      expect(out.state).toEqual(s)
    }
  }
})

test('fail-closed (clause 3): a clear that went through after a dialog opened submits nothing; the box text is kept', () => {
  const out = step(ON({ ...CLEARING, dialogOpen: true, held: ['later '] }), cleared(1, true))
  expect(out.effects).toEqual([tone('nothing')])
  expect(out.state.clearing).toBe(null)
  expect(out.state.sending).toEqual([])
  expect(out.state.returning).toEqual(['Create a file. '])
  expect(out.state.held).toEqual(['later '])
  expect(out.state.note).toBe('not sent: a dialog opened; the text returns to the box when it closes')
  // when the box is free, the box text goes back first, then the held utterance
  expect(step(out.state, { kind: 'session', status: 'idle' }, '').effects)
    .toEqual([{ append: 'Create a file. ', id: 2 }, { append: 'later ', id: 3 }])
})

test('row: a send while another submit waits behind a running turn queues a second one', () => {
  const [a, b] = run(ON({ sending: [{ id: 7, text: 'B.' }], nextId: 8 }), [cmd(1, 'send'), cleared(8, true)], 'C. ')
  expect(a.effects).toEqual([{ clearBox: 'send', text: 'C.', id: 8 }])
  expect(b.effects).toEqual([{ submit: 'C.', id: 9 }, tone('sent')])
  expect(b.state.sending).toEqual([{ id: 7, text: 'B.' }, { id: 9, text: 'C.' }])
})

const SENDING = { sending: [{ id: 1, text: 'B.' }, { id: 2, text: 'C.' }], nextId: 3 }

test('row: a submit resolved ok leaves the others pending', () => {
  const out = step(ON(SENDING), submitted(1, true))
  expect(out.effects).toEqual([])
  expect(out.state.sending).toEqual([{ id: 2, text: 'C.' }])
})

test('identity is the id: two pending submits of the same text resolve by id', () => {
  const out = step(ON({ sending: [{ id: 1, text: 'B.' }, { id: 2, text: 'B.' }] }), submitted(2, true))
  expect(out.state.sending).toEqual([{ id: 1, text: 'B.' }])
})

test('row: a rejected submit puts its text back in the box; the other pending one is not appended', () => {
  const out = step(ON(SENDING), submitted(1, false), '')
  expect(out.effects).toEqual([{ append: 'B. ', id: 3 }, tone('nothing')])
  expect(out.state.note).toBe('not sent: the text is back in the box')
  expect(out.state.sending).toEqual([{ id: 2, text: 'C.' }])
})

test('fail-closed (clause 3): a rejected submit while a dialog is open is kept, not appended', () => {
  const out = step(ON({ sending: [{ id: 1, text: 'B.' }], dialogOpen: true }), submitted(1, false), '')
  expect(out.effects).toEqual([tone('nothing')])
  expect(out.state.returning).toEqual(['B. '])
  expect(out.state.held).toEqual([])
  expect(out.state.sending).toEqual([])
})

test('row: a submit result whose id is not pending changes nothing', () => {
  const s = ON({ sending: [{ id: 2, text: 'C.' }] })
  const out = step(s, submitted(5, false))
  expect(out.effects).toEqual([])
  expect(out.state).toEqual(s)
})

test('row D21: a box holding a paste or an image is not sent by voice', () => {
  for (const box of ['[Pasted text #1 +40 lines]', 'fix this [Pasted text #2 +3 lines] please ', '[Image #1]', 'see [Image #3] ']) {
    const out = step(ON(), cmd(1, 'send'), box)
    expect(out.effects).toEqual([tone('nothing')])
    expect(out.state.clearing).toBe(null)
    expect(out.state.note).toBe('press Enter: the box holds a paste')
  }
})

test('fail-closed: a paste form given with the g flag is matched on every send (the reducer stays pure)', () => {
  const cfg = { ...CFG, pasteForms: [/\[Image #\d+\]/g] }
  for (let i = 0; i < 3; i++) {
    expect(step(ON(), cmd(1, 'send'), '[Image #1]', cfg).effects).toEqual([tone('nothing')])
  }
})

test('row: a blank box: nothing to send', () => {
  const out = step(ON(), cmd(1, 'send'), '   ')
  expect(out.effects).toEqual([tone('nothing')])
  expect(out.state.note).toBe('nothing to send')
  expect(out.state.clearing).toBe(null)
})

test('row D11: voice_submit false: press Enter to send', () => {
  const out = step(ON(), cmd(1, 'send'), 'Create a file. ', { ...CFG, voiceSubmit: false })
  expect(out.effects).toEqual([tone('nothing')])
  expect(out.state.note).toBe('press Enter to send')
  expect(out.state.clearing).toBe(null)
})

test('row: held text is not in the submit', () => {
  const [a, b] = run(ON({ held: ['extra '] }), [cmd(1, 'send'), cleared(1, true)], 'Create a file. ')
  expect(a.effects).toEqual([{ clearBox: 'send', text: 'Create a file.', id: 1 }])
  expect(b.effects).toEqual([{ submit: 'Create a file.', id: 2 }, tone('sent')])
  expect(b.state.held).toEqual(['extra '])
})

test('long text (Review Focus 2): a 6,000-character box is cleared and submitted whole', () => {
  const box = ('Write it down. ').repeat(400)
  expect(box.length).toBe(6000)
  const [a, b] = run(ON(), [cmd(1, 'send'), cleared(1, true)], box)
  expect(a.effects).toEqual([{ clearBox: 'send', text: box.trimEnd(), id: 1 }])
  expect(b.effects).toEqual([{ submit: box.trimEnd(), id: 2 }, tone('sent')])
})

test('row D14: test mode, helper off: voice on at once, no helper, no load timer', () => {
  const s = freeze({ ...initial({ testMode: true, versionChecked: true }) })
  const out = step(s, { kind: 'voice', on: true, now: 1000, helper: 'off' })
  expect(out.effects).toEqual([])
  expect(out.state.voice).toBe('on')
  expect(out.state.startedAt).toBe(null)
  const later = step(out.state, { kind: 'tick', now: 92000 })
  expect(later.effects).toEqual([])
  expect(later.state).toEqual(out.state)
})

test('fail-closed D14: helper off is ignored outside test mode', () => {
  const out = step(base(), { kind: 'voice', on: true, now: 1000, helper: 'off' })
  expect(out.effects).toEqual([{ startHelper: true }])
  expect(out.state.voice).toBe('starting')
})

test('row: scratch clears the box and drops held text at once; no sound yet', () => {
  const out = step(ON({ held: ['old '] }), cmd(1, 'scratch'), 'typed and heard ')
  expect(out.effects).toEqual([{ clearBox: 'scratch', text: 'typed and heard ', id: 1 }])
  expect(out.state.held).toEqual([])
  expect(out.state.scratching).toBe(1)
})

test('row: scratch cleared: sound cleared', () => {
  const out = step(ON({ scratching: 1, nextId: 2 }), scratchDone(1, true))
  expect(out.effects).toEqual([tone('cleared')])
  expect(out.state.scratching).toBe(null)
})

test('row: scratch refused: sound nothing and a note', () => {
  const out = step(ON({ scratching: 1, nextId: 2 }), scratchDone(1, false, 'dialog'))
  expect(out.effects).toEqual([tone('nothing')])
  expect(out.state.note).toBe('not cleared: the box could not be emptied')
  expect(out.state.scratching).toBe(null)
})

test('fix round 2: a scratch result whose id is not pending changes nothing', () => {
  for (const s of [ON(), ON({ scratching: 1, nextId: 2 })]) {
    const out = step(s, scratchDone(7, true))
    expect(out.effects).toEqual([])
    expect(out.state).toEqual(s)
  }
})

test('fix round 2 (review S6): while « scratch that » is clearing, a send acts not; heard text is held', () => {
  const s = ON({ scratching: 1, nextId: 2, lastSeq: 1 })
  // the box read before the scratch landed still holds the old text: it must never be sent
  const send = step(s, cmd(2, 'send'), 'Delete the build folder. ')
  expect(send.effects).toEqual([tone('nothing')])
  expect(send.state.clearing).toBe(null)
  expect(send.state.note).toBe('not done: « scratch that » is still clearing the box')
  expect(step(s, text(2, 'next'), 'Delete the build folder. ').state.held).toEqual(['next '])
  // once it answered, the next send works on the box as read then
  const done = step(s, scratchDone(1, true))
  expect(step(done.state, cmd(2, 'send'), 'New. ').effects).toEqual([{ clearBox: 'send', text: 'New.', id: 2 }])
  // text heard while the scratch was clearing lands in the emptied box when it answers
  const [heard, answered] = run(s, [text(2, 'next'), scratchDone(1, true)], '')
  expect(heard.state.held).toEqual(['next '])
  expect(answered.effects).toEqual([tone('cleared'), { append: 'next ', id: 2 }])
  expect(answered.state.held).toEqual([])
})

test('row: readback speaks the box, not as a reply; no submit', () => {
  const out = step(ON(), cmd(1, 'readback'), 'Check this. ')
  expect(out.effects).toEqual([{ helper: { op: 'speak', id: 's1', text: 'Check this.', reply: false } }])
  expect(out.state.speakingId).toBe('s1')
})

test('row clause 5: a command phrase at the very end of the box is not read back; one in the middle is', () => {
  expect(step(ON(), cmd(1, 'readback'), 'Tell him to send it').effects)
    .toEqual([{ helper: { op: 'speak', id: 's1', text: 'Tell him to', reply: false } }])
  expect(step(ON(), cmd(1, 'readback'), 'Please send it to him').effects)
    .toEqual([{ helper: { op: 'speak', id: 's1', text: 'Please send it to him', reply: false } }])
})

test('row: readback of an empty box: sound nothing', () => {
  expect(step(ON(), cmd(1, 'readback'), '').effects).toEqual([tone('nothing')])
  expect(step(ON(), cmd(1, 'readback'), 'send it').effects).toEqual([tone('nothing')])
})

test('fail-closed: while a send is clearing, heard text is held; scratch and readback act not, with the sound nothing (M4)', () => {
  const s = ON({ ...CLEARING, lastSeq: 1 })
  const t = step(s, text(2, 'next'), 'Create a file. ')
  expect(t.effects).toEqual([])
  expect(t.state.held).toEqual(['next '])
  for (const name of ['scratch', 'readback']) {
    const out = step(s, cmd(3, name), 'Create a file. ')
    expect(out.effects).toEqual([tone('nothing')])
    expect(out.state).toEqual({ ...s, lastSeq: 3, note: BUSY })
  }
  // held text is not flushed by a session event while the clear is pending
  expect(step(t.state, { kind: 'session', status: 'busy' }, '').effects).toEqual([])
})

test('row: the first permission prompt of a wait is announced once', () => {
  const e: Event = { kind: 'session', status: 'waiting', waitingFor: 'permission prompt' }
  const [a, b] = run(ON(), [e, e])
  expect(a.effects).toEqual([{ helper: { op: 'speak', id: 's1', text: 'Permission needed', reply: false } }])
  expect(a.state.dialogOpen).toBe(true)
  expect(b.effects).toEqual([])
})

test('row: an unknown waitingFor counts as a dialog, with no speech', () => {
  const out = step(ON(), { kind: 'session', status: 'waiting', waitingFor: 'something new' })
  expect(out.effects).toEqual([])
  expect(out.state.dialogOpen).toBe(true)
})

test('session events track the dialog whatever the voice state', () => {
  expect(step(base(), { kind: 'session', status: 'waiting', waitingFor: 'permission prompt' }).state.dialogOpen).toBe(true)
  expect(step(base({ voice: 'dead', dialogOpen: true }), { kind: 'session', status: 'idle' }).state.dialogOpen).toBe(false)
})

test('row: a typed key stops a speak in flight', () => {
  expect(step(ON({ speakingId: 's1' }), { kind: 'typed' }).effects).toEqual([{ helper: { op: 'stop' } }])
})

test('row: a typed key stops the helper speaking on its own (a repeat, « Voice on »)', () => {
  expect(step(ON({ helperState: 'speaking' }), { kind: 'typed' }).effects).toEqual([{ helper: { op: 'stop' } }])
})

test('row: a typed key with nothing speaking does nothing', () => {
  expect(step(ON(), { kind: 'typed' }).effects).toEqual([])
})

test('row: spoke for the current id clears speakingId', () => {
  expect(step(ON({ speakingId: 's1' }), { ev: 'spoke', id: 's1', ok: true }).state.speakingId).toBe(null)
})

test('row: spoke for a replaced id changes nothing', () => {
  const s = ON({ speakingId: 's2' })
  const out = step(s, { ev: 'spoke', id: 's1', ok: true, stopped: true })
  expect(out.effects).toEqual([])
  expect(out.state).toEqual(s)
})

test('row: a failed speak gives the note « can\'t speak »; speakingId cleared only for its own id', () => {
  const own = step(ON({ speakingId: 's1' }), { ev: 'spoke', id: 's1', ok: false })
  expect(own.state.note).toBe("can't speak")
  expect(own.state.speakingId).toBe(null)
  const other = step(ON({ speakingId: 's2' }), { ev: 'spoke', id: 's1', ok: false })
  expect(other.state.note).toBe("can't speak")
  expect(other.state.speakingId).toBe('s2')
})

const ANSWER = 'Done.\n\n**Aloud:** I created hello.txt.'

test('row: a subagent turn is never spoken', () => {
  expect(step(ON(), { kind: 'turn', answer: ANSWER, reason: 'answer', isSubagent: true }).effects).toEqual([])
})

test('row: an aborted turn is not spoken', () => {
  expect(step(ON(), { kind: 'turn', answer: ANSWER, reason: 'aborted', isSubagent: false }).effects).toEqual([])
})

test('row: a turn ending in error, refusal or an unknown reason is announced as an error', () => {
  for (const reason of ['error', 'refusal', 'something new']) {
    expect(step(ON(), { kind: 'turn', answer: ANSWER, reason, isSubagent: false }).effects)
      .toEqual([{ helper: { op: 'speak', id: 's1', text: 'The turn ended with an error.', reply: true } }])
  }
})

test('row: an answer with the marker speaks the extracted part', () => {
  const out = step(ON(), { kind: 'turn', answer: ANSWER, reason: 'answer', isSubagent: false })
  expect(out.effects).toEqual([{ helper: { op: 'speak', id: 's1', text: 'I created hello.txt.', reply: true } }])
  expect(out.state.speakingId).toBe('s1')
  expect(out.state.misses).toBe(0)
})

test('row: an answer with no marker speaks the fallback and counts a miss', () => {
  const out = step(ON(), { kind: 'turn', answer: 'Done.', reason: 'answer', isSubagent: false })
  expect(out.effects).toEqual([{ helper: { op: 'speak', id: 's1', text: FALLBACK, reply: true } }])
  expect(out.state.misses).toBe(1)
  // a marker whose spoken part scrubs to nothing is not a miss (Task 6: hadMarker true)
  expect(step(ON(), { kind: 'turn', answer: 'x\n\n**Aloud:** send it', reason: 'answer', isSubagent: false }).state.misses).toBe(0)
})

test('row: no turn is spoken while voice is off, dead or starting', () => {
  for (const voice of ['off', 'dead'] as const) {
    const s = base({ voice })
    for (const answer of [ANSWER, 'Done.']) {
      const out = step(s, { kind: 'turn', answer, reason: 'answer', isSubagent: false })
      expect(out.effects).toEqual([])
      expect(out.state).toEqual(s) // no miss counted either
    }
  }
  // D2-1: while starting, an answer is not spoken and no miss is counted, but the note says it is on screen
  const s = base({ voice: 'starting', misses: 2 })
  for (const answer of [ANSWER, 'Done.']) {
    const out = step(s, { kind: 'turn', answer, reason: 'answer', isSubagent: false })
    expect(out.effects).toEqual([])
    expect(out.state.misses).toBe(2)
    expect(out.state.note).toBe('a reply came while voice was starting; it is on screen')
  }
  // a subagent's or an aborted turn is no reply: nothing changes
  expect(step(s, { kind: 'turn', answer: ANSWER, reason: 'answer', isSubagent: true }).state).toEqual(s)
  expect(step(s, { kind: 'turn', answer: ANSWER, reason: 'aborted', isSubagent: false }).state).toEqual(s)
})

test('C4-R1: the while-starting note never replaces a note already set', () => {
  const s = base({ voice: 'starting', note: 'the last « send it » did not finish: check the box' })
  const out = step(s, { kind: 'turn', answer: ANSWER, reason: 'answer', isSubagent: false })
  expect(out.state.note).toBe('the last « send it » did not finish: check the box')
})

test('C4-O2: a spoken reply clears the while-starting note and no other note', () => {
  const D21 = 'a reply came while voice was starting; it is on screen'
  const spoken = step(ON({ note: D21 }), { kind: 'turn', answer: ANSWER, reason: 'answer', isSubagent: false })
  expect(spoken.effects).toHaveLength(1)
  expect(spoken.state.note).toBeNull()
  const errored = step(ON({ note: D21 }), { kind: 'turn', answer: ANSWER, reason: 'error', isSubagent: false })
  expect(errored.effects).toHaveLength(1)
  expect(errored.state.note).toBeNull()
  const other = step(ON({ note: 'the text may already be in the box' }), { kind: 'turn', answer: ANSWER, reason: 'answer', isSubagent: false })
  expect(other.effects).toHaveLength(1)
  expect(other.state.note).toBe('the text may already be in the box')
})

test('row: a state line sets helperState and the status shows its word', () => {
  for (const word of ['listening', 'hearing', 'speaking', 'paused'] as const) {
    const out = step(ON({ helperState: 'loading' }), { ev: 'state', state: word })
    expect(out.state.helperState).toBe(word)
    expect(statusText(out.state)).toContain(word)
  }
})

test('row: mic_silent replaces the state word: microphone, not listening', () => {
  const out = step(ON(), { ev: 'error', code: 'mic_silent' })
  expect(out.state.micError).toBe('mic_silent')
  expect(statusText(out.state)).toContain('microphone')
  expect(statusText(out.state)).not.toContain('listening')
})

test('row: a state line never clears micError', () => {
  const [a, b] = run(ON({ micError: 'mic_silent' }), [{ ev: 'state', state: 'speaking' }, { ev: 'state', state: 'listening' }])
  expect(a.state.micError).toBe('mic_silent')
  expect(b.state.micError).toBe('mic_silent')
  expect(statusText(b.state)).toContain('microphone')
  expect(statusText(b.state)).not.toContain('listening')
})

test('row: mic ok clears micError; the state word shows again', () => {
  const out = step(ON({ micError: 'mic_silent' }), { ev: 'mic', ok: true })
  expect(out.state.micError).toBe(null)
  expect(statusText(out.state)).toContain('listening')
})

test('row: no_mic then an unasked exit: voice dead; the status names the microphone and the log path', () => {
  const [, b] = run(ON(), [{ ev: 'error', code: 'no_mic' }, { kind: 'helperExit', asked: false }])
  expect(b.state.voice).toBe('dead')
  expect(statusText(b.state)).toContain('microphone')
  expect(statusText(b.state)).toContain(LOG)
  expect(statusText(b.state)).not.toContain('listening')
})

test('row: tts_failed and stt_failed are named in the note; voice stays on', () => {
  for (const code of ['tts_failed', 'stt_failed']) {
    const out = step(ON(), { ev: 'error', code, detail: 'boom' })
    expect(out.state.note).toContain(code)
    expect(out.state.voice).toBe('on')
  }
})

test('row: a fatal start error keeps its detail through the exit that follows', () => {
  for (const code of ['model_missing', 'low_memory', 'bad_config', 'mic_busy']) {
    const [a, b] = run(base({ voice: 'starting', startedAt: 0, helperState: 'loading' }),
      [{ ev: 'error', code, detail: 'C:/nope/kokoro.onnx' }, { kind: 'helperExit', asked: false }])
    expect(a.state.note).toContain('C:/nope/kokoro.onnx')
    expect(a.state.note).toContain(code)
    expect(b.state.voice).toBe('dead')
    expect(b.state.note).toContain('C:/nope/kokoro.onnx')
    expect(statusText(b.state)).toContain(LOG)
  }
})

test('a stale non-fatal note is replaced by « voice stopped » and the log path at an unasked exit', () => {
  const [, b] = run(ON(), [{ ev: 'error', code: 'tts_failed', detail: 'boom' }, { kind: 'helperExit', asked: false }])
  expect(b.state.note).not.toContain('tts_failed')
  expect(statusText(b.state)).toContain('voice stopped')
  expect(statusText(b.state)).toContain(LOG)
})

test('row D18: no ready 90 s after start: helper stopped, voice dead, with the reason and the log path', () => {
  const out = step(base({ voice: 'starting', startedAt: 5000, helperState: 'loading' }), { kind: 'tick', now: 5000 + 91000 })
  expect(out.effects).toEqual([{ stopHelper: true }])
  expect(out.state.voice).toBe('dead')
  expect(out.state.note).toContain('voice did not start in 90 seconds')
  expect(out.state.note).toContain(LOG)
})

test('row: a tick 30 s after start does nothing', () => {
  const s = base({ voice: 'starting', startedAt: 5000 })
  const out = step(s, { kind: 'tick', now: 5000 + 30000 })
  expect(out.effects).toEqual([])
  expect(out.state).toEqual(s)
})

test('row: moved then an unasked exit: « voice moved to another session »', () => {
  const [a, b] = run(ON(), [{ ev: 'state', state: 'moved' }, { kind: 'helperExit', asked: false }])
  expect(statusText(a.state)).toBe('voice moved to another session')
  expect(statusText(b.state)).toBe('voice moved to another session')
})

test('row: an unasked exit while on: voice dead, « voice stopped » with the log path, never listening', () => {
  const out = step(ON({ speakingId: 's1' }), { kind: 'helperExit', asked: false })
  expect(out.effects).toEqual([])
  expect(out.state.voice).toBe('dead')
  expect(out.state.speakingId).toBe(null)
  expect(statusText(out.state)).toContain('voice stopped')
  expect(statusText(out.state)).toContain(LOG)
  expect(statusText(out.state)).not.toContain('listening')
})

test('row: /voice off stops the helper; « voice off »; the asked exit that follows changes nothing', () => {
  const [a, b] = run(ON({ speakingId: 's1' }), [{ kind: 'voice', on: false, now: 0, helper: 'real' }, { kind: 'helperExit', asked: true }])
  expect(a.effects).toEqual([{ stopHelper: true }])
  expect(a.state.voice).toBe('off')
  expect(a.state.speakingId).toBe(null)
  expect(statusText(a.state)).toBe('voice off')
  expect(b.effects).toEqual([])
  expect(b.state).toEqual(a.state)
})

test('row: /voice off with held text and no dialog appends it first', () => {
  expect(step(ON({ held: ['x '] }), { kind: 'voice', on: false, now: 0, helper: 'real' }, '').effects).toEqual([{ append: 'x ', id: 1 }, { stopHelper: true }])
})

test('row: /voice off with held text and a dialog drops it, with a note', () => {
  const out = step(ON({ held: ['x '], dialogOpen: true }), { kind: 'voice', on: false, now: 0, helper: 'real' }, '')
  expect(out.effects).toEqual([{ stopHelper: true }])
  expect(out.state.held).toEqual([])
  expect(out.state.note).toBe('1 held utterance dropped')
})

test('row: an asked exit the reducer did not order turns voice off; never listening', () => {
  const out = step(ON(), { kind: 'helperExit', asked: true })
  expect(out.state.voice).toBe('off')
  expect(statusText(out.state)).not.toContain('listening')
})

test('row: /voice on from off or dead starts the helper and resets the run', () => {
  for (const voice of ['off', 'dead'] as const) {
    const out = step(base({ voice, lastSeq: 7, micError: 'no_mic', note: 'old' }), { kind: 'voice', on: true, now: 1234, helper: 'real' })
    expect(out.effects).toEqual([{ startHelper: true }])
    expect(out.state.voice).toBe('starting')
    expect(out.state.startedAt).toBe(1234)
    expect(out.state.lastSeq).toBe(0)
    expect(out.state.micError).toBe(null)
    expect(out.state.note).toBe(null)
  }
})

test('row: five bad lines in a row stop voice; a good line between resets the count', () => {
  const bad: Event = { kind: 'badLine' }
  const outs = run(ON(), [bad, bad, bad, bad, bad])
  outs.slice(0, 4).forEach((o) => expect(o.effects).toEqual([]))
  expect(outs[4].effects).toEqual([{ stopHelper: true }])
  expect(outs[4].state.voice).toBe('dead')
  expect(outs[4].state.note).toContain('protocol error')
  const reset = run(ON(), [bad, bad, bad, bad, { ev: 'state', state: 'listening' }, bad, bad, bad, bad])
  reset.forEach((o) => expect(o.effects).toEqual([]))
  expect(reset[reset.length - 1].state.voice).toBe('on')
})

test('row: two speak effects in a row carry different ids', () => {
  const [a, b] = run(ON(), [cmd(1, 'readback'), cmd(2, 'readback')], 'Check this. ')
  const id = (o: Out) => (o.effects[0] as { helper: { id: string } }).helper.id
  expect(id(a)).not.toBe(id(b))
  expect(b.state.nextSpeakId).toBe(a.state.nextSpeakId + 1)
})

test('row D14: in test mode the status starts with TEST MODE', () => {
  for (const voice of ['off', 'starting', 'on', 'dead'] as const) {
    expect(statusText(freeze({ ...initial({ testMode: true, versionChecked: true }), voice })).startsWith('TEST MODE')).toBe(true)
  }
})

test('row: an unchecked version shows on the status line', () => {
  expect(statusText(freeze({ ...initial({ testMode: false, versionChecked: false }), voice: 'on' }))).toContain('not checked on this version')
})

test('fail-closed: helper lines change nothing while voice is off or dead; text and cmd do nothing while starting', () => {
  for (const voice of ['off', 'dead'] as const) {
    const s = base({ voice })
    for (const e of [{ ev: 'ready', protocol: 1 }, { ev: 'state', state: 'listening' }, text(1, 'x'), cmd(1, 'send')] as Event[]) {
      const out = step(s, e, 'Create a file. ')
      expect(out.effects).toEqual([])
      expect(out.state.voice).toBe(voice)
      expect(out.state.helperState).toBe(null)
    }
  }
  const starting = base({ voice: 'starting', startedAt: 0 })
  for (const e of [text(1, 'x'), cmd(1, 'send')]) {
    expect(step(starting, e, 'Create a file. ').effects).toEqual([])
  }
})

// --- Fix round 1 (review of Task 7: M1, M2, M3, M4, M6) ---

const OFF: Event = { kind: 'voice', on: false, now: 0, helper: 'real' }

test('M1 (review S1): /voice off while a send is clearing keeps held text; it lands only after the clear answered', () => {
  const a = step(ON({ clearing: { id: 1, text: 'A.' }, nextId: 2, held: ['x '] }), OFF, 'A. ')
  expect(a.effects).toEqual([{ stopHelper: true }])
  expect(a.state.held).toEqual(['x '])
  expect(a.state.clearing).toEqual({ id: 1, text: 'A.' })
  // the clear lands after voice off: it still submits (review S7; D15; ruling I1), with no sound (no helper)
  const b = step(a.state, cleared(1, true), '')
  expect(b.effects).toEqual([{ submit: 'A.', id: 2 }])
  // the next session event returns the held text to the box
  expect(step(b.state, { kind: 'session', status: 'busy' }, '').effects).toEqual([{ append: 'x ', id: 3 }])
})

test('M2 (review S2): box text from a send that did not go out is never dropped by /voice off during a dialog', () => {
  const typed = 'A long prompt I typed by hand. '
  const [, , c] = run(ON(), [cmd(1, 'send'), { kind: 'session', status: 'waiting', waitingFor: 'x' }, cleared(1, true)], typed)
  expect(c.effects).toEqual([tone('nothing')])
  const off = step(c.state, OFF, '')
  expect(off.effects).toEqual([{ stopHelper: true }])
  expect(off.state.returning).toEqual([typed])
  expect(off.state.note).toBe(null)
  expect(statusText(off.state)).toContain('1 unsent text kept')
  // the dialog closes: the text goes back into the (empty) box, voice off or not
  const back = step(off.state, { kind: 'session', status: 'idle' }, '')
  expect(back.effects).toEqual([{ append: typed, id: 2 }])
  // its fill went through: it is no longer kept or pending
  const done = step(back.state, fill(2, true))
  expect(done.state.returning).toEqual([])
  expect(done.state.appending).toEqual([])
})

test('M2: held utterances are still dropped by /voice off during a dialog (row 69); kept box text is not', () => {
  const out = step(ON({ dialogOpen: true, held: ['x '], returning: ['Typed. '] }), OFF, '')
  expect(out.state.held).toEqual([])
  expect(out.state.returning).toEqual(['Typed. '])
  expect(out.state.note).toBe('1 held utterance dropped')
})

test('M2: a refused fill of kept box text keeps it (never moved into droppable held text); unanswered gives it up', () => {
  const s = ON(APPENDING('Typed. ', true))
  const refused = step(s, fill(4, false, 'dialog'))
  expect(refused.state.returning).toEqual(['Typed. '])
  expect(refused.state.held).toEqual([])
  expect(step(refused.state, OFF, '').state.returning).toEqual(['Typed. '])
  const lost = step(s, fill(4, false, 'unanswered'))
  expect(lost.state.returning).toEqual([])
  expect(lost.state.appending).toEqual([])
  expect(lost.state.note).toBe('the text may already be in the box')
})

test('M2: scratch does not drop kept box text', () => {
  const out = step(ON({ returning: ['Typed. '], held: ['old '] }), cmd(1, 'scratch'), 'x ')
  expect(out.state.held).toEqual([])
  expect(out.state.returning).toEqual(['Typed. '])
})

test('M3 (review S3): a fill refused for a dialog counts as a dialog: a send right after issues no clear', () => {
  const [a, b] = run(ON({ ...APPENDING('Again. '), nextId: 5 }), [fill(4, false, 'dialog'), cmd(1, 'send')], 'Do it. ')
  expect(a.state.dialogOpen).toBe(true)
  expect(b.effects).toEqual([])
  expect(b.state.clearing).toBe(null)
  // the next status but waiting closes it and returns the held text
  const c = step(b.state, { kind: 'session', status: 'idle' }, 'Do it. ')
  expect(c.state.dialogOpen).toBe(false)
  expect(c.effects).toEqual([{ append: 'Again. ', id: 5 }])
})

test('M4 (review S8): a clear that never answers no longer wedges voice: /voice on resets it, with a note', () => {
  const outs = run(ON(), [cmd(1, 'send'), OFF, { kind: 'voice', on: true, now: 5, helper: 'real' },
    { ev: 'ready', protocol: 1 }, cmd(1, 'send')], 'A. ')
  expect(outs[2].state.clearing).toBe(null)
  expect(outs[2].state.note).toBe('the last « send it » did not finish: check the box')
  expect(outs[4].effects).toEqual([{ clearBox: 'send', text: 'A.', id: 2 }])
})

test('M6: a second ready while voice is on is ignored (a re-sent seq cannot apply twice)', () => {
  const s = ON({ lastSeq: 5 })
  const a = step(s, { ev: 'ready', protocol: 1 })
  expect(a.effects).toEqual([])
  expect(a.state).toEqual(s)
  expect(step(a.state, text(3, 'again')).effects).toEqual([])
})

// --- Fix round 2 (re-review N1, N2; controller rulings: ids on clear, append, submit; session end) ---

test('N1: kept box text that starts with a space or a newline goes back once, then is released', () => {
  for (const typed of ['  indented prompt. ', '\nsecond line. ']) {
    const outs = run(ON(), [cmd(1, 'send'), { kind: 'session', status: 'waiting', waitingFor: 'x' }, cleared(1, true)], typed)
    const back = step(outs[2].state, { kind: 'session', status: 'idle' }, '')
    expect(back.effects).toEqual([{ append: typed.trimEnd() + ' ', id: 2 }])
    const done = step(back.state, fill(2, true))
    expect(done.state.returning).toEqual([])
    expect(done.state.appending).toEqual([])
    // the next utterances append only themselves
    const [m, n] = run(done.state, [text(2, 'More.'), text(3, 'Again.')], typed.trimEnd() + ' ')
    expect(m.effects).toEqual([{ append: 'More. ', id: 3 }])
    expect(n.effects).toEqual([{ append: 'Again. ', id: 4 }])
  }
})

test('N2: a late result of a clear abandoned by /voice on is ignored; the new send submits once, nothing put back', () => {
  const before = run(ON(), [cmd(1, 'send'), OFF, { kind: 'voice', on: true, now: 5, helper: 'real' },
    { ev: 'ready', protocol: 1 }, cmd(1, 'send')], 'A. ')
  const s = before[4].state
  expect(s.clearing).toEqual({ id: 2, text: 'A.' })
  // the abandoned clear (id 1) answers first, then the pending one (id 2)
  const [late, now] = run(s, [cleared(1, true), cleared(2, true)], '')
  expect(late.effects).toEqual([])
  expect(late.state).toEqual(s)
  expect(now.effects).toEqual([{ submit: 'A.', id: 3 }, tone('sent')])
  expect(now.state.sending).toEqual([{ id: 3, text: 'A.' }])
  expect(now.state.returning).toEqual([])
  // the other order: the pending one first, the abandoned one after
  const [first, second] = run(s, [cleared(2, true), cleared(1, true)], '')
  expect(first.effects).toEqual([{ submit: 'A.', id: 3 }, tone('sent')])
  expect(second.effects).toEqual([])
  expect(second.state.sending).toEqual([{ id: 3, text: 'A.' }])
  expect(second.state.returning).toEqual([])
})

test('review coincidence: a refused kept fill is not released by an equal-text fill of an utterance', () => {
  const a = step(ON({ returning: ['Same. '] }), text(1, 'Same.'), '')
  expect(a.effects).toEqual([{ append: 'Same. ', id: 1 }, { append: 'Same. ', id: 2 }])
  const [b, c] = run(a.state, [fill(1, false, 'no_composer'), fill(2, true)])
  expect(b.state.returning).toEqual(['Same. '])
  expect(c.state.returning).toEqual(['Same. '])
  expect(c.state.appending).toEqual([])
})

test('ruling I1: a session end drops held and kept text with the count, abandons pending results, and stops voice', () => {
  const s = ON({ held: ['x '], returning: ['Typed. '], clearing: { id: 1, text: 'A.' }, sending: [{ id: 2, text: 'B.' }],
    appending: [{ id: 3, text: 'y ', kept: false }], nextId: 4 })
  const end = step(s, { kind: 'sessionEnd' }, '')
  expect(end.effects).toEqual([{ stopHelper: true }])
  expect(end.state.voice).toBe('off')
  expect(end.state.held).toEqual([])
  expect(end.state.returning).toEqual([])
  // fix round 3 (R1): held 1 + kept 1 + the pending send's clear 1 + in-flight append 1; the pending submit's fate
  // is unknown, so it is said apart
  expect(end.state.note).toBe('4 unsent texts dropped; 1 text may have been sent')
  expect(statusText(end.state)).toBe('voice off · 4 unsent texts dropped; 1 text may have been sent')
  // nothing of the old session can reach the next session's box, nor be submitted
  for (const e of [cleared(1, true), submitted(2, false), fill(3, false, 'dialog'), fill(3, false, 'no_composer'), { kind: 'session', status: 'idle' } as Event]) {
    const late = step(end.state, e, '')
    expect(late.effects).toEqual([])
    expect(late.state).toEqual(end.state)
  }
  // with nothing held, the status is plain « voice off »
  expect(statusText(step(ON(), { kind: 'sessionEnd' }).state)).toBe('voice off')
})

test('R1 (re-review r2, X2): text in flight at a session end is counted; its late refusal changes nothing', () => {
  const [, end, late] = run(ON(), [text(1, 'Lost words.'), { kind: 'sessionEnd' }, fill(1, false, 'no_composer')], '')
  expect(end.state.note).toBe('1 unsent text dropped')
  expect(late.effects).toEqual([])
  expect(statusText(late.state)).toBe('voice off · 1 unsent text dropped')
  // a submit pending at the end: may have been sent, not « dropped »
  const sub = step(ON({ sending: [{ id: 1, text: 'B.' }, { id: 2, text: 'C.' }], nextId: 3 }), { kind: 'sessionEnd' })
  expect(sub.state.note).toBe('2 texts may have been sent')
})

test('ruling I1: /voice off without a session end keeps kept text', () => {
  const out = step(ON({ returning: ['Typed. '], held: ['x '], dialogOpen: true }), OFF, '')
  expect(out.state.returning).toEqual(['Typed. '])
  expect(out.state.note).toBe('1 held utterance dropped')
})
