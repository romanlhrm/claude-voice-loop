# Claude Voice Loop

I wanted to talk to Claude Code and hear it answer, so I made this.

You talk, your words show up in the prompt box, and nothing is sent until you say "send it". Claude does the work and then reads you a short summary of what it did. The full answer stays on screen.

The speech recognition and the voice both run on your machine. Your audio never goes anywhere. The text you send goes to Claude, the same as when you type it.

## What you can say

| Say | What happens |
|---|---|
| "send it" | Sends what is in the box |
| "scratch that" | Empties the box |
| "read it back" | Reads the box to you, so you can check it before sending |
| "stop listening" | Pauses, and only "start listening" is heard until then |
| "start listening" | Starts again |
| "say that again" | Repeats the last answer |

You can stop talking to think for as long as you want, because a pause never sends anything. You can also type in the box while you talk. If Claude is speaking and you want it to stop, press any key.

You can dictate in English, Spanish or French. The commands are in English.

## What you need

- Windows. I built it on Windows 11 and it doesn't run on Mac or Linux.
- Claude Code. The last version I checked is in `checked-version.txt`.
- Python 3.11, a microphone and speakers.
- About 1.5 GB of free memory. You don't need a GPU.

## Install

1. Get the code and the Python packages:

   ```
   git clone https://github.com/romanlhrm/claude-voice-loop
   cd claude-voice-loop
   pip install -r requirements.txt
   ```

2. Download the speech recognition model once. The voice helper works offline and never downloads anything itself, so this has to be done first:

   ```
   python -c "import onnx_asr; onnx_asr.load_model('nemo-parakeet-tdt-0.6b-v3', quantization='int8')"
   ```

3. Download the two files for the voice, about 350 MB together, and put them in any folder:
   - [kokoro-v1.0.onnx](https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx)
   - [voices-v1.0.bin](https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin)

4. Open `voice-loop.config.json` and change the first three lines: where your `python.exe` is, and where you put those two files. Use `/` in the paths.

5. Add the `launcher` folder to your PATH, so you can start it from any project.

## Use it

Go to your project and run:

```
claude-voice
```

Then type `/voice-loop` before your first message. It takes a moment to load, says "Voice on", and then it is listening. Type `/voice-loop` again to turn it off.

A normal `claude` session doesn't change. Voice only exists in a session you start with `claude-voice`.

If you want another voice, change `voice` in the config. I use `bm_george`.

## How it works

There are two parts. A Claude Code add-on (`addon/`, TypeScript) handles the prompt box, the status line and what gets sent. A Python helper (`helper/`) handles the sound: [Silero VAD](https://github.com/snakers4/silero-vad) notices when you start and stop talking, [Parakeet](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) turns it into text, and [Kokoro](https://github.com/thewh1teagle/kokoro-onnx) is the voice.

The first version had a long silence after every sentence and it didn't feel like a fluid text. Now it prepares the next sentences while the current one is playing. In my tests a gap of 2.41 seconds went down to 0.02. You can still hear one when a very short sentence comes before a long one.

The microphone is closed while Claude speaks, so it can't hear itself say "send it".

## What it doesn't do

- You can't interrupt it by voice. Press a key.
- If you paste text or an image in the box, you have to press Enter yourself. Voice won't send it.
- Command words get removed from what it reads to you, so "I'll send it from Gmail" is heard as "I'll from Gmail".
- A Claude Code update can break it. If the status line says `not checked on this version`, it hasn't been tested on yours.

The full list of limits, status messages and errors is in [docs/reference.md](docs/reference.md).

Claude Code now has its own `/voice` and `/voice call` too. I tried a call and it feels like a conversation, but I couldn't always tell when a message was sent into the session. Here nothing is sent until you say "send it".

## Tests

```
python -m pytest tests/unit -q
claude plugin test addon
```

`tests/integration` uses the real models and plays sound. The scripts in `evals/` and `tools/` open real Claude Code sessions and still have my own folders written in them (`C:\dev\claude-voice-loop-bench` and Python in `C:\Program Files\Python311`), so change those first if you want to run them.

I built this with Claude Code. Some comments in the code mention rulings and reviews by number. Those are from my build notes, which are not in this repo.

If you try it and something breaks, or you have an idea that could be cool to add, open an issue.

## License

MIT. The models have their own licenses.
