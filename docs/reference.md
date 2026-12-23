# Reference

The long version of the [README](../README.md): every status message, error and limit.

Talk to Claude Code and hear its answers. A Claude Code add-on (`addon/`) starts a helper (`helper/`) that listens to the microphone, recognises speech and speaks Claude's reply aloud. Voice exists only in an interactive session started with `claude-voice`.

## Start

1. Run `claude-voice` (`launcher/claude-voice.cmd`). It clears `ANTHROPIC_API_KEY` and the four `VOICE_LOOP_*` variables the add-on reads (`VOICE_LOOP_TEST`, `VOICE_LOOP_HELPER`, `VOICE_LOOP_AUDIO_DIR`, `VOICE_LOOP_EVENT_LOG`) for that session, then runs `claude --plugin-dir <this repo>\addon` with whatever else you typed.
2. Voice starts only with `/voice-loop`. Every session start (a resumed session or a reload of the add-on included) leaves voice off, and the status line says `voice off · /voice-loop turns voice on`. After `/voice-loop` the status line says `voice starting` while the helper loads, then `voice on`, then `speaking` while it says « Voice on » aloud, then `listening`. Send `/voice-loop` before your first message: a thread whose first message went out with voice off has no spoken summaries until `/clear`.
3. `/voice-loop` turns voice off or on; `/voice-loop status` shows the status line, the miss count and the log file path.
4. Settings are in `voice-loop.config.json` (voice, speech timing, microphone lock and log folders, `voice_submit`). Command phrases are in `phrases.json`.

A plain `claude` session and a `claude -p` run show nothing of voice, and `claude-voice -p` starts no helper.

Dictation is English, Spanish or French. Command phrases are English.

## What you say

Heard text is appended to the end of the prompt box, and what you type meanwhile is kept; a pause never sends. « send it », « scratch that » and « read it back » act only when they end an utterance; « stop listening » and « say that again » act only as the whole utterance (« okay stop listening » lands in the box as text); « start listening » acts only as the whole utterance while paused, and said while listening it lands in the box as text.

| Say | What happens |
|---|---|
| « send it » | Ends an utterance. The turn is sent only when an utterance ends in « send it »: what is sent is the box, which is then empty. |
| « scratch that » | Empties the whole box, typed text included. |
| « read it back » | Speaks the box. It sends nothing. |
| « stop listening » | Pauses: only « start listening » is heard until then. |
| « start listening » | Resumes, only while paused: said while listening, it is text. |
| « say that again » | Repeats the last spoken reply. |

What is spoken is the reply from the last `**Aloud:**` to its end, with paths reduced to file names, fenced code removed, inline code with a space or a leading `-` replaced by « a command » (other inline code is read as written: for example `pytest` is heard « pytest »), and command phrases removed. Before speaking, the helper also drops any clause whose sounds match a command phrase (for example « sendit », « reed it back »). A typed key or a paste stops the speech. While a dialog is open, heard text is held and « send it », « scratch that » and « read it back » do nothing; « stop listening », « start listening » and « say that again » still act, because the helper handles them without knowing about dialogs. The held text lands when the box returns.

## The status line

| It says | It means |
|---|---|
| `voice off` | Voice is off; `/voice-loop` turns it on. |
| `voice starting` | The helper is loading (up to 90 s). |
| `voice on` | The helper has loaded and has not yet reported a state. |
| `listening`, `hearing`, `speaking`, `paused` | The helper's own state. `speaking` lasts until the speech has ended and the microphone is open again. |
| `N held` | `N` heard texts wait for a dialog to close. |
| `sending` | A send has not finished. |
| `N unsent texts kept` | Text that could not be sent is kept and returns to the box. |
| `voice moved to another session` | Another session took the microphone. |
| `not checked on this version` | The add-on was checked on another Claude Code version (`checked-version.txt`). |

When the helper stops, hangs at start, or loses the mic, the status line says so; it never says listening then.

| Failure | The status line says |
|---|---|
| The helper does not load in 90 s | `voice stopped · voice did not start in 90 seconds; log: <path>` |
| No microphone, or a silent one | `no microphone found` or `I can't hear the microphone` |
| The helper stops | `voice stopped`, with the error's code and the log path (for example `model_missing`, `mic_busy`, `bad_config: <key>`, `low_memory`) |
| The helper exits or cannot be opened before its first line (for example the config's `python` is missing) | `voice stopped · helper did not start: <reason>; log: <path>`, the reason being the first 200 characters of the error, else of the helper's last error output, else `exit code <n>`, else `signal <name>` when a signal ended it, else `exit code unknown` |
| A reply completes while voice is starting | `a reply came while voice was starting; it is on screen`, kept after the helper loads; the reply is not spoken and is not counted in `misses` |
| Five unreadable helper lines in a row | `voice stopped · protocol error: ... ; log: <path>` |
| The config or `phrases.json` cannot be read | `voice off` with the reason; voice does not start |
| A fill into the box is refused | the text is held (`N held`); when the fill got no answer it is not retried and the status line says `the text may already be in the box` |
| A send refused | `not sent: ...` with the reason (a dialog is open, the clear was refused); `press Enter: the box holds a paste` |
| `/voice-loop` is refused when the add-on registers it | `/voice-loop could not be registered: voice stays off (see the log)`; the reason is in the event log, which exists in test mode only; a config problem shows its own reason instead |

The helper's own log is `%LOCALAPPDATA%\claude-voice-loop\logs\helper.log`.

## Limits

- The helper opens no network connection.
- The helper is told to quit when the session ends (a `/clear` is not an end) or when `/voice-loop` turns voice off, and the add-on closes its process 2 s later at the latest, its load included: one timer bounds the whole stop, unless its call throws, in which case the close waits for the helper's exit.
- A host call that never answers inside a queued voice event (`prompt.read`, `prompt.fill`, `process.open`, ...) freezes the add-on's later voice events and the reply of `/voice-loop`; a session end or an off still quits the helper and closes it within the 2 s above, and the status line says `voice off` (L1).
- A session end or an off that lands while the host is still answering the helper's start is applied when it answers: that helper is told to quit then, so the 2 s above count from that answer (L2).
- On `quit` or a closed pipe the helper exits from its input reader, which needs the interpreter: if an engine call holds it, that exit waits, and the add-on's 2 s close is the bound (L4).
- Text said during a permission question lands in the box afterwards.
- A helper stuck after start for a reason other than the mic is not detected.
- A new reply cuts one being spoken: when sends queue during a turn, about 6 s of the first answer is heard, then the next.
- A box holding a paste or an image is sent with Enter, not by voice.
- « send it » reads the box again just before clearing it: a key typed since the first read stops the send (`not sent: the box changed; send again or press Enter`), but a key typed between that second read and the clear (a window not measured) is wiped with the box and not sent.
- « scratch that » also drops held text; kept unsent text from a failed send survives it and returns to the box.
- A change to the add-on's own files ends the helper and loses held text; voice stays off until `/voice-loop`.
- After a session end that is not `/clear` and has no new start (for example `/resume`), `/voice-loop` turns voice on again once the end has finished.
- When `/voice-loop` turns voice on in a thread whose first request went out with voice off, or after a session end that is not `/clear` (for example `/resume`), the status line adds `spoken summaries may start only with the next thread (/clear)` until the next send by voice or until another note replaces it. A `/clear` never shows it. A thread resumed in a new `claude-voice --resume` process shows no note, and whether it hears spoken summaries was not checked.
- By voice, `acceptEdits` behaves as typed or as `claude -p`, with no extra prompts; auto mode is not established to behave the same.
- Command phrases are removed from spoken text even inside ordinary prose: « I'll send it from Gmail » is spoken « I'll from Gmail ».
- A clause that sounds like a command phrase is not spoken; it stays on screen. A clause that only holds a phrase's sounds is dropped too (« descend it »).
- The match is by sound, clause by clause: a misspelled phrase split by punctuation (« send. itt », « reed. it back ») or by the cut of a sentence over 300 characters, or said in a reduced form inside a longer sentence, can still be spoken. The microphone is closed while the voice plays, which is the guard for those.
- A removed path can leave a sentence broken (« The root is now. ») or take its full stop with it (« Go up to »), and a removed command phrase can leave one broken.
- A link is spoken as « a link »; a slash command in a reply is heard without its slash (« clear » for `/clear`).
- A slash token that contains a letter and is not one of the 29 pairs in the add-on's list (`on/off`, `pass/fail`, ...) is read as a folder path and reduced to its last part: « $5/month » is heard « month », « A/B test » « B test », « Mon/Wed/Fri » « Fri ».
- A folder name longer than three words is partly spoken.
- A loose separator (a `/` or `\` standing alone) is dropped and the words around it are heard: for example `src / billing / x` is heard « src billing x ». Folder words in front of a removed path, and a leftover of a variable that is not a plain `%NAME%`, can be heard: for example `%ProgramFiles(x86)%\Tool\a.exe` is heard « %ProgramFiles(x86)a.exe ».
- A slash token whose every part holds a digit is read as a number form (a date, a ratio), so a folder path made only of numbers is heard.
- Two slash shapes are reduced on purpose rather than read: `+/-` is heard « +- » and `w/ you` « w you ».
- In the spoken part, the text from the first line holding ``` or ~~~ onwards is not read aloud; « The rest is on screen. » is said in its place.
- The `**Aloud:**` marker is read only when every fence line before it is a plain fence at column 0 with no HTML-block or link-definition start (outside a code block) above that fence line; otherwise the reply is left on screen (« The reply is on screen »). An HTML block or link definition with no fence line after it does not stop the marker.
- A construct that hides a fence line from this scan is not listed; the scan was checked against CommonMark and marked 18.4.2.
- `prompt.compose` carries no sign of a subagent render, so the voice section may reach subagents, whose endings are never spoken.
- Another recogniser, another OS, or command phrases in another language are not supported.
- Outside test mode the event log is off, so a pump error, a failed send or close, or a timed-out send shows only through the status line.
- Two helpers started within the 5 s take-over window can lose log lines; a third claimer of the microphone lock in one instant leaves two helpers listening until the first one's 1 s re-read sees the other's id and it exits.
- A killed helper leaves `mic.lock` with a dead process id, which the next start handles; if a live process has that number by then, the next start waits up to 5 s for it, then stops with `mic_busy` (L5).
- When another session takes the microphone, the helper that had it exits within about 1 s of the lock changing hands, and the utterance it was hearing then is lost (L6).
- A stop sent while the helper is waiting for a chunk of speech to be synthesised is acted on when that wait ends, because it waits on the helper's loop thread: always for the first chunk, for a later one only if it is not ready in time (a Low: the strict xfail in `tests/integration/test_helper.py`) (L7).
- When a sentence is shorter than the time the next one takes to synthesise, a gap can still be heard. After a stop or a replacement, the next speech first waits for the sentence being synthesised at that moment.
- An append, a clear or a submit the add-on had already handed to the host when a session end lands can still take effect after it. The status line counts their texts (`N unsent texts dropped`, `N texts may have been sent`); a clear that lands then submits nothing (L8).
- A session end that lands after « send it » and before the send's clear is issued leaves the text in the box and sends nothing, while the status line says `1 unsent text dropped`: the box holds more than the note says (SC1).
- A stop that times out can show `voice off` while the host's close is still finishing, about 170 ms; one 2 s timer bounds the whole helper stop, the send and the close included. The quit timer uses `clock.every` as a one-shot, because the add-on's allow-list has no other timer call.
- Two short windows: `voice starting` with no helper opened, when a file load is raced by a command (the status line then ends at the 90 s load timer); if the timer call itself throws, a second helper can start beside the old one, and the mic lock bounds the overlap.
- When `/voice-loop` turns voice off, a heard text already waiting behind other work is dropped and counted (`1 heard text dropped: its helper was stopped`), not put in the box (L9).

## Checks

The allow-list check fails on any file under `addon/` outside its stated list (the manifest, `hooks/hooks.json`, script files directly in `hooks/` (a `*.d.ts` there fails), `types/`, `tsconfig.json`, and the host-generated `addon/.claude-plugin/types/` files, which pass: that folder needs no deleting before the gate). Its source scan covers every script file under `addon/`, test files and `*.d.ts` declarations included, except the host-generated declarations under `.claude-plugin/`; the add-on's code is written by this build, so the scan guards a slip, not code written to get past it (an alias such as `const f = globalThis.fetch` or `args.wait = false` passes it; the kit pin on the exact submit argument catches any `wait` at run time).

`bash tools/gate.sh` runs the unit tests, the integration tests (real models; it plays sound), `claude plugin validate addon`, `claude plugin test addon`, the allow-list check and the single-definition check (`tests/unit/test_single_definition.py`; the gate prints `FAIL single-definition` when that test is absent, never `SKIP`). `evals/e10_isolation.py` and `evals/e14_commands.py` are the isolation and commands checks. E10's check (f) starts no helper (nothing types `/voice-loop`), so it uses no microphone and speaks nothing; its control types `/voice-loop` only under the test root and starts only the fake marker helper (`--only fc` runs it alone); if the settings `env` block stops applying, the control ends BENCH INVALID at the first status line without « TEST MODE », before it types anything, so no helper starts.

E6 runs `claude -p`, whose child has no question-dialog tool, so it cannot see the second named failure, a dialog opened for the questions (R6): that check is live, at acceptance.
