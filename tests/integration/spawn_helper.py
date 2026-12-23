"""A parent for the parent-death tests: starts the helper as its child, writes the helper's
process id to <pidfile> at once, and writes <ready-file> when the helper says `ready`.

With --keep-pipe it also hands a duplicate of the helper's input pipe (write end) to a
sleeping child, so the pipe stays open when this process is killed: only the helper's own
parent watchdog can then end it. R5: the sleeper's pid goes to <pidfile>.sleeper, the
sleep is bounded at 120 s, and the test kills it.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(Path(__file__).parent))
from conftest import helper_argv  # noqa: E402


def write_whole(path, text):
    p = Path(path)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text)
    tmp.replace(p)


def main():
    args = sys.argv[1:]
    pidfile = Path(args[0])
    keep = "--keep-pipe" in args
    ready_file = args[args.index("--ready-file") + 1] if "--ready-file" in args else None
    work = pidfile.parent / (pidfile.name + ".work")
    (work / "audio").mkdir(parents=True, exist_ok=True)
    cfg = json.loads((ROOT / "voice-loop.config.json").read_text(encoding="utf-8"))
    cfg["lock_path"], cfg["log_dir"] = str(work / "mic.lock"), str(work / "logs")
    (work / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    helper = subprocess.Popen(
        [*helper_argv(cfg["python"]), "--config", str(work / "config.json"), "--audio-dir", str(work / "audio")],
        cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    write_whole(pidfile, str(helper.pid))
    if keep:   # I-1: the sleeper holds the output read end too, or a dead reader would end the helper by a broken pipe
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                                   stdin=helper.stdin, stdout=helper.stdout)
        write_whole(str(pidfile) + ".sleeper", str(sleeper.pid))
    for raw in helper.stdout:
        if b'"ev":"ready"' in raw:
            if ready_file:
                write_whole(ready_file, str(helper.pid))
            if keep:
                break              # stop reading: only the sleeper holds the pipe from here on
    if keep:
        time.sleep(120)            # bounded; the test kills this process


main()
