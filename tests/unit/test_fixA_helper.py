"""Review A, fix round B, seam « helper »: one pin per ruled finding (H1, H3, H4, H6, H7, P3)."""
import io
import os
import queue
import subprocess
import sys
import threading

from fakes import SPEECH, _feed, idle, ready, speak

from helper import protocol


# ---- H4: a non-string op, or a deeply nested line, is ignored; the reader lives on -------------

def test_h4_decode_ignores_an_op_that_is_not_a_string():
    for line in ('{"op":["quit"]}', '{"op":{"a":1}}', '{"op":1}', '{"op":null}'):
        assert protocol.decode(line) is None, line


def test_h4_decode_ignores_a_deeply_nested_line():
    deep = '{"op":"speak","x":' + "[" * 100000 + "]" * 100000 + "}"
    assert protocol.decode(deep) is None


def test_h4_the_reader_survives_a_bad_op_and_still_acts_on_quit(monkeypatch):
    # fix-offend: the reader now acts on quit itself (shutdown, stubbed here: the real one ends the process)
    import helper.main as hm
    events = queue.Queue()
    monkeypatch.setattr(hm.S, "pre", b'{"op":["x"]}\n{"op":"quit"}\n')
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"")))
    codes = []

    class Exited(BaseException):
        pass

    def stub(code):
        codes.append(code)
        raise Exited
    monkeypatch.setattr(hm, "shutdown", stub)
    died = []
    old = threading.excepthook
    threading.excepthook = lambda a: died.append(type(a.exc_value).__name__)
    try:
        t = threading.Thread(target=hm.reader, args=(events, False))
        t.start(); t.join(5)
    finally:
        threading.excepthook = old
    assert died == ["Exited"] and codes == [0] and list(events.queue) == []


# ---- H6: a stale aside file never makes claim or release raise --------------------------------

def _live_child():
    return subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])


def test_h6_claim_with_a_stale_aside_reports_the_live_owner(tmp_path):
    from helper.lock import claim, owner
    p = tmp_path / "mic.lock"
    child = _live_child()
    try:
        p.write_text(str(child.pid))
        (tmp_path / f"mic.lock.{os.getpid()}.old").write_text("4242")   # left by an earlier helper with my pid
        assert claim(p, os.getpid()) == child.pid
        assert owner(p) == os.getpid()      # the claim went through, as for a lock without a stale aside
    finally:
        child.terminate(); child.wait()


def test_h6_release_with_a_stale_grab_file_still_releases(tmp_path):
    from helper.lock import claim, owner, release
    p = tmp_path / "mic.lock"
    claim(p, 111)
    (tmp_path / "mic.lock.111.rel").write_text("999")
    release(p, 111)
    assert owner(p) is None and not p.exists()


def test_h6_claim_never_raises_any_os_error(tmp_path, monkeypatch):
    import helper.lock as lk
    p = tmp_path / "mic.lock"

    def gone(path, pid):
        raise FileNotFoundError("the folder went away")
    monkeypatch.setattr(lk, "_create", gone)
    assert lk.claim(p, 111) == lk.BUSY


# ---- H1: « speaking » is on the status line before the first chunk is synthesised ---------------

def test_h1_speaking_goes_out_before_the_first_synth():
    loop, eng, out = ready()
    real_synth, seen = eng.synth, []

    def synth(text):
        if not seen:
            seen.append(out.of("state")[-1]["state"])     # the state line Roman sees during this synth
        return real_synth(text)
    eng.synth = synth
    assert out.of("state")[-1]["state"] == "listening"
    loop.on_op(speak("s1", "A short reply."))
    assert seen == ["speaking"]


def test_h1_voice_on_says_speaking_once_before_its_synth():
    from fakes import make
    loop, eng, out = make()
    real_synth, seen = eng.synth, []
    eng.synth = lambda text: (seen.append([d["state"] for d in out.of("state")]), real_synth(text))[1]
    loop.start()
    idle(loop, eng, 1.0)
    assert seen[0] == ["speaking"]
    assert [d["state"] for d in out.of("state")] == ["speaking", "listening"]   # no repeated line


# ---- H3: a piece ended by the 30 s cap is plain text, never a command ------------------------------

def _capped(said, paused=False):
    loop, eng, out = ready()
    loop._paused = paused
    pieces = list(said)
    eng.transcribe = lambda audio: pieces.pop(0)
    _feed(loop, eng, SPEECH, 31.0)          # 31 s without a 0.7 s pause: the cap cuts at 30.016 s
    idle(loop, eng, 1.0)
    return [(d["ev"], d.get("text") or d.get("name")) for d in out.lines() if "seq" in d]


def test_h3_a_send_it_that_only_the_cap_ends_does_not_send():
    evs = _capped(["I will write the report and send it", "to Bob tomorrow."])
    assert evs == [("text", "I will write the report and send it"), ("text", "to Bob tomorrow.")]


def test_h3_the_piece_after_the_cap_still_ends_on_silence_and_its_command_counts():
    evs = _capped(["I will write the report and", "send it to Bob, send it"])
    assert evs == [("text", "I will write the report and"), ("text", "send it to Bob,"), ("cmd", "send")]


def test_h3_a_capped_piece_while_paused_is_dropped_even_if_it_says_start_listening():
    assert _capped(["start listening", "x"], paused=True) == []


def test_h3_endpointer_marks_only_a_cap_end_as_capped():
    import numpy as np
    from helper.endpoint import Endpointer
    f = np.ones(512, dtype=np.float32)
    ep = Endpointer(silence_s=0.7, max_s=1.0)
    outs = [(ep.feed(0.9, f) is not None, ep.capped) for _ in range(32)]
    assert outs[-1] == (True, True) and not any(o for o, _ in outs[:-1])     # 32 frames = 1.024 s: the cap
    for _ in range(3):
        ep.feed(0.9, f)
    ends = [(ep.feed(0.0, f) is not None, ep.capped) for _ in range(22)]
    assert ends[-1] == (True, False)                                          # 22 quiet frames = 0.704 s: silence


# ---- H7 (helper half) and H9: the helper keeps a closed allow-list of environment variables -------

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HOSTILE = {"LOG_LEVEL": "DEBUG", "PHONEMIZER_ESPEAK_LIBRARY": r"C:\evil\espeak.dll",
           "PHONEMIZER_ESPEAK_DATA_PATH": r"C:\evil", "ONNX_PROVIDER": "Evil", "HF_HOME": r"C:\evil",
           "HF_HUB_CACHE": r"C:\evil", "HF_ENDPOINT": "http://evil", "ORT_LOAD_CONFIG_FROM_MODEL": "1",
           "XDG_CACHE_HOME": r"C:\evil", "COVERAGE_PROCESS_START": r"C:\evil\cov.ini", "SOME_TEAM_SWITCH": "1",
           "SD_ENABLE_ASIO": "1", "SYSTEMROOT": r"C:\evil", "PATH": r"C:\evil"}


def test_h7_importing_the_helper_deletes_every_variable_and_sets_only_its_own():
    code = "import json, os, helper.main; print(json.dumps(dict(os.environ)))"
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                       env={**os.environ, **HOSTILE}, timeout=60)
    import json
    env = json.loads(r.stdout.strip().splitlines()[-1])
    assert sorted(env) == ["HF_HOME", "HF_HUB_DISABLE_TELEMETRY", "HF_HUB_OFFLINE", "PATH", "SYSTEMROOT"], sorted(env)
    assert env["HF_HUB_OFFLINE"] == env["HF_HUB_DISABLE_TELEMETRY"] == "1"
    assert env["HF_HOME"] == os.path.join(os.path.expanduser("~"), ".cache", "huggingface")
    for v in (env["SYSTEMROOT"], *env["PATH"].split(os.pathsep)):     # from the shell, never the inherited value
        assert "evil" not in v.lower() and os.path.isdir(v), v


def test_h7_started_with_E_s_a_hostile_pythonpath_or_appdata_runs_nothing(tmp_path):
    marker = tmp_path / "marker.txt"
    plant = f"open({str(marker)!r}, 'a').write(__name__ + '\\n')\n"
    (tmp_path / "pp").mkdir()
    (tmp_path / "pp" / "sitecustomize.py").write_text(plant)
    site_dir = tmp_path / "appdata" / "Python" / f"Python{sys.version_info[0]}{sys.version_info[1]}" / "site-packages"
    site_dir.mkdir(parents=True)
    (site_dir / "usercustomize.py").write_text(plant)
    (site_dir / "evil.pth").write_text(f"import builtins; {plant}")
    cfg = tmp_path / "bad.json"
    cfg.write_text("{}")
    r = subprocess.run([sys.executable, "-E", "-s", "-u", "-m", "helper.main", "--config", str(cfg)],
                       cwd=ROOT, capture_output=True, text=True, timeout=60,
                       env={**os.environ, "PYTHONPATH": str(tmp_path / "pp"), "APPDATA": str(tmp_path / "appdata")})
    assert not marker.exists(), marker.read_text()
    assert r.returncode == 2 and '"code":"bad_config"' in r.stdout, (r.returncode, r.stdout, r.stderr[-800:])


# ---- P3: every part between .,!?; of a chunk's phonemes is at most 500 long (Kokoro cuts at 510) -------

def _parts(phonemes):
    import re
    return [p.strip() for p in re.split(r"[.,!?;]", phonemes)]


def test_p3_fit_splits_until_every_part_is_at_most_the_limit_and_drops_nothing():
    from helper.speech import fit
    text = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu, nu xi omicron pi rho sigma tau"
    phon = lambda t: t.upper() * 3                   # a fake phonemizer: 3 phonemes per character
    pieces = fit(text, phon, limit=60)
    assert len(pieces) > 1 and " ".join(pieces) == text
    assert all(len(p) <= 60 for piece in pieces for p in _parts(phon(piece)))


def test_p3_fit_keeps_a_chunk_that_already_fits_whole_and_splits_an_unbroken_run():
    from helper.speech import fit
    assert fit("Short and fine, really.", lambda t: t, limit=500) == ["Short and fine, really."]
    run = "x" * 1200
    pieces = fit(run, lambda t: t, limit=500)
    assert "".join(pieces) == run and all(len(p) <= 500 for p in pieces)
