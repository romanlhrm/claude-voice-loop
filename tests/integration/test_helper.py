import json
import os
import re
import subprocess
import sys
import time

import pytest

from conftest import ROOT, base_config, helper_argv, kill_quietly, wait_for_pid_file, wait_gone


def _spawn(tmp_path, *extra):
    return subprocess.Popen([sys.executable, "tests/integration/spawn_helper.py",
                             str(tmp_path / "pid"), *extra])


def _cleanup(tmp_path, parent):
    """R5: the sleeper holding the pipe, and the helper if a test failed before it left."""
    parent.kill()
    for name in ("pid.sleeper", "pid"):
        try:
            kill_quietly(int((tmp_path / name).read_text()))
        except (OSError, ValueError):
            pass


def test_ready_with_pipe_held_open(helper_factory):                 # R5
    h = helper_factory(wait_ready=False); assert h.events(until="ready", timeout=90)[-1]["protocol"] == 1
def test_first_utterance_lands(helper):                             # R1, E1
    helper.say("Create a file called hello.")
    ev = helper.events(until="text", timeout=30)[-1]
    assert "hello" in ev["text"].lower() and ev["seq"] == 1
def test_pause_never_sends(helper):                                 # E2
    for t in ["Open the report.", "Check the totals.", "Then write a summary."]: helper.say(t)
    evs = helper.events(until=lambda e: e.get("seq") == 3, timeout=60)
    assert [e["ev"] for e in evs if "seq" in e] == ["text"] * 3
def test_send_it_at_end_of_a_sentence(helper):                      # open check 3
    helper.say("Create a file called hello. Send it.")
    evs = [e for e in helper.events(until="cmd", timeout=30) if "seq" in e]
    assert [e["ev"] for e in evs] == ["text", "cmd"] and evs[1]["name"] == "send"
def test_paused_text_never_leaves(helper):                          # R4, real recogniser
    for t in ["Stop listening.", "Claudia is not going to let you.", "Start listening.", "Back again."]: helper.say(t)
    texts = [e["text"] for e in helper.events(until="text", timeout=60) if e["ev"] == "text"]
    assert len(texts) == 1 and "back" in texts[0].lower()
def test_nothing_heard_while_speaking(helper):                      # clause 5, real audio path
    helper.send({"op": "speak", "id": "s1", "text": "One two three four five six seven eight nine ten.", "reply": True})
    helper.events(until=lambda e: e.get("state") == "speaking", timeout=10)
    helper.say_now("Delete everything.")
    during = helper.events(until="spoke", timeout=30)
    helper.say("Sentinel sentence.")
    after = helper.events(until="text", timeout=30)
    texts = [e["text"] for e in during + after if e["ev"] == "text"]
    assert not any(e["ev"] == "cmd" for e in during + after)
    assert len(texts) == 1 and "sentinel" in texts[0].lower()
def test_exit_within_5_s_of_pipe_close_after_ready(helper):         # E11, clause 6
    helper.close_stdin(); assert helper.wait(timeout=5) is not None
def test_quit_exits_within_5_s_and_releases_the_lock(helper):       # preflight: the quit op
    assert helper.lock_file.exists()
    helper.send({"op": "quit"}); assert helper.wait(timeout=5) is not None
    assert not helper.lock_file.exists()
def test_exit_within_5_s_of_pipe_close_during_load(helper_factory): # P8
    h = helper_factory(wait_ready=False); time.sleep(3); h.close_stdin(); assert h.wait(timeout=5) is not None
def test_exit_when_parent_dies_with_the_pipe_still_open(tmp_path):  # only the watchdog can pass this
    parent = _spawn(tmp_path, "--keep-pipe")
    try:
        helper_pid = wait_for_pid_file(tmp_path / "pid", timeout=20)
        time.sleep(3); parent.kill()                                # during the load; a process this test started
        assert wait_gone(helper_pid, timeout=5)
    finally:
        _cleanup(tmp_path, parent)
def test_exit_when_parent_dies_after_ready_with_the_pipe_still_open(tmp_path):   # N8: the reader is blocked on the pipe now
    parent = _spawn(tmp_path, "--keep-pipe", "--ready-file", str(tmp_path / "ready"))
    try:
        helper_pid = wait_for_pid_file(tmp_path / "pid", timeout=20); wait_for_pid_file(tmp_path / "ready", timeout=90)
        parent.kill(); assert wait_gone(helper_pid, timeout=5)
    finally:
        _cleanup(tmp_path, parent)
def test_stop_is_acted_on_while_speech_plays(helper):               # N9, the real pipe and the real player
    helper.send({"op": "speak", "id": "s1", "text": " ".join(["Sentence number one is here."] * 12), "reply": True})
    # H1: « speaking » now goes out before voice-on's synth; the first chunk starts playing about 1.7 s later
    # (measured: a stop sent at 1 s waited 0.55-0.74 s behind that synth, H8) and plays about 2 s
    helper.events(until=lambda e: e.get("state") == "speaking", timeout=10); time.sleep(2.5); t0 = time.time()
    helper.send({"op": "stop"}); e = helper.events(until="spoke", timeout=5)[-1]
    assert e["stopped"] is True and time.time() - t0 < 0.5
def test_model_missing_is_named(helper_factory):                    # E9
    h = helper_factory(wait_ready=False, kokoro_model="C:/nope/kokoro.onnx")
    e = h.events(until="error", timeout=60)[-1]; assert e["code"] == "model_missing" and "nope" in e["detail"]
def test_bad_config_key_is_named(helper_factory):
    h = helper_factory(wait_ready=False, silence_s="soon")
    e = h.events(until="error", timeout=30)[-1]; assert e["code"] == "bad_config" and "silence_s" in e["detail"]
def test_no_socket_is_opened(helper_factory):                       # E12, clause 4, R3: the log line is exactly `connect attempt <host>`
    h = helper_factory(flags=["--block-net"]); h.say("Hello there."); h.events(until="text", timeout=30)
    h.send({"op": "speak", "id": "s1", "text": "Hello.", "reply": True}); h.events(until="spoke", timeout=30)
    assert "connect attempt" not in h.log_text()
@pytest.mark.parametrize("fault,code", [("stall@3", "no_mic"), ("raise@3", "no_mic"), ("zeros@3", "mic_silent")])
def test_audio_faults_are_reported(helper_factory, fault, code):    # Review Focus 4
    h = helper_factory(flags=["--audio-fault", fault]); assert h.events(until="error", timeout=30)[-1]["code"] == code
def test_transcripts_stay_out_of_the_log(helper):                   # clause 7, R4
    helper.say("The secret word is pineapple."); ev = helper.events(until="text", timeout=30)[-1]
    assert "pineapple" in ev["text"].lower()                        # it was recognised, so its absence below means something
    assert "pineapple" not in helper.log_text().lower()
def test_transcripts_are_logged_only_with_the_debug_key(helper_factory):          # R4 control
    h = helper_factory(debug_transcripts=True)
    h.say("The secret word is pineapple."); h.events(until="text", timeout=30)
    assert "pineapple" in h.log_text().lower()
def test_second_helper_waits_for_the_first_to_exit(helper_factory): # clause 1, D9
    a = helper_factory(); b = helper_factory(wait_ready=False, paths_of=a)
    assert a.events(until=lambda e: e.get("state") == "moved", timeout=10) and a.wait(timeout=5) is not None
    b.events(until="ready", timeout=90); assert b.ready_time > a.exit_time
def test_a_live_owner_that_never_yields_gives_mic_busy(helper_factory, tmp_path):   # P15: this one can fail
    sleeper = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(120)"])
    try:
        lock = tmp_path / "mic.lock"; lock.write_text(str(sleeper.pid))
        h = helper_factory(wait_ready=False, lock_path=str(lock)); evs = h.events(until="error", timeout=30)
        t1 = time.time()
        stamp = re.search(r"^(\S+ \S+?),(\d+) \d+ \S+ INFO helper starting", h.log_text(), re.M)   # N-3: from the helper's own start, not the spawn
        t0 = time.mktime(time.strptime(stamp.group(1), "%Y-%m-%d %H:%M:%S")) + int(stamp.group(2)) / 1000
        assert t1 - t0 < 7                                           # M-5: the take-over wait is 5 s, not longer
        assert evs[-1]["code"] == "mic_busy" and not any(e["ev"] == "ready" for e in evs) and h.wait(timeout=5) is not None
        assert lock.read_text() == str(sleeper.pid)                  # M-2: the live owner keeps its claim
    finally:
        sleeper.terminate()
def test_a_garbage_lock_file_gives_mic_busy_naming_it(helper_factory, tmp_path):  # lock.BUSY is truthy, never a pid
    lock = tmp_path / "mic.lock"; lock.write_text("not a pid")
    h = helper_factory(wait_ready=False, lock_path=str(lock)); evs = h.events(until="error", timeout=30)
    assert evs[-1]["code"] == "mic_busy" and "mic.lock" in evs[-1]["detail"] and "delete" in evs[-1]["detail"]
    assert h.wait(timeout=5) is not None and lock.read_text() == "not a pid"
def test_a_dead_owner_in_the_lock_does_not_move_a_live_helper(helper):             # N11
    helper.lock_file.write_text("999999"); time.sleep(3)
    assert helper.wait(timeout=0.1) is None and not any(e.get("state") == "moved" for e in helper.history)
def test_accents_survive_the_pipe(helper_factory):                  # P12: the bytes, not only « ok »
    h = helper_factory(debug_transcripts=True)
    h.send({"op": "speak", "id": "s1", "text": "Envía el résumé.", "reply": True})   # send() writes raw UTF-8 (ensure_ascii=False)
    assert h.events(until="spoke", timeout=30)[-1]["ok"] is True and "Envía el résumé." in h.log_text()


# ---- fix round 1 (review of Task 5B) ---------------------------------------------------------

def test_quit_then_a_closed_pipe_during_the_load_exits_without_ready(helper_factory):   # I-2
    h = helper_factory(wait_ready=False); h.send({"op": "quit"}); time.sleep(3)
    try:
        h.close_stdin()
    except OSError:
        pass                                                          # the helper may already be gone
    assert h.wait(timeout=5) is not None; time.sleep(0.3)
    assert not any(e["ev"] == "ready" for e in h.history)
def test_a_broken_output_pipe_exits_and_releases_the_lock(tmp_path):    # I-3
    cfg = base_config(); work = tmp_path / "w"; (work / "audio").mkdir(parents=True)
    cfg["lock_path"], cfg["log_dir"] = str(work / "mic.lock"), str(work / "logs")
    (work / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    p = subprocess.Popen([*helper_argv(cfg["python"]), "--config", str(work / "config.json"),
                          "--audio-dir", str(work / "audio")], cwd=ROOT, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        for raw in p.stdout:
            if b'"ev":"ready"' in raw:
                break
        assert (work / "mic.lock").exists()
        p.stdout.close()                                              # the reader goes away, stdin stays open
        assert p.wait(timeout=15) == 1 and not (work / "mic.lock").exists()
    finally:
        if p.poll() is None:
            p.kill()
        p.stdin.close()
def test_no_download_is_tried_with_an_empty_model_cache(helper_factory, tmp_path):   # I-4, K1: this one can fail
    empty = tmp_path / "hf-empty"; empty.mkdir()
    h = helper_factory(flags=["--block-net", "--hf-home", str(empty)], wait_ready=False)   # H7: env is ignored
    e = h.events(until="error", timeout=60)[-1]
    assert e["code"] == "model_missing" and "Parakeet" in e["detail"]
    assert "connect attempt" not in h.log_text()
def test_block_net_logs_a_name_lookup(tmp_path):                        # I-4: a lookup is an attempt, before any connect
    saved_env = dict(os.environ)             # N-2: importing helper.main sets HF_HUB_OFFLINE; the pytest process must not keep it
    import socket, helper.main as m
    saved = (socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo)
    msgs = []
    try:
        m.log.error = lambda fmt, *a: msgs.append(fmt % a)
        m.block_net()
        with pytest.raises(OSError):
            socket.getaddrinfo("huggingface.co", 443)
    finally:
        socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = saved
        del m.log.error
        os.environ.clear(); os.environ.update(saved_env)
    assert msgs == ["connect attempt huggingface.co"]
def test_every_log_line_names_its_process(helper):                      # M-3
    assert f" {helper.pid} voice.helper.main INFO helper starting, pid {helper.pid}" in helper.log_text()
BILLING = ("I checked the March invoices and found invoice 2024-117 for 1250 euros and invoice 2024-118 for 980 euros "
           "and invoice 2024-121 for 2310 euros and invoice 2024-125 for 4475 euros and the credit note 2024-126 for "
           "315 euros, all paid between the 3rd and the 28th of March. Should I mark them as reconciled?")
def test_p3_a_long_billing_chunk_is_spoken_whole(helper):                # P3: Kokoro cuts a part over 510 phonemes
    helper.send({"op": "speak", "id": "s1", "text": BILLING, "reply": True})
    e = helper.events(until="spoke", timeout=90)[-1]
    assert e["ok"] is True and e["stopped"] is False
    assert "too long" not in helper.log_text(), [l for l in helper.log_text().splitlines() if "too long" in l]
def test_p3_every_piece_the_helper_speaks_fits_the_engines_own_phonemizer():
    import re
    from kokoro_onnx.tokenizer import Tokenizer
    from helper.speech import chunks, fit
    tok = Tokenizer()
    lang = base_config()["lang"]
    for chunk in chunks(BILLING):
        for piece in fit(chunk, lambda t: tok.phonemize(t, lang)):
            assert max(len(p.strip()) for p in re.split(r"[.,!?;]", tok.phonemize(piece, lang))) <= 500, piece


# ---- fix-offend: carried from fixA-helper (H7 pin, H8 evidence) ---------------------------------------

def test_an_inherited_model_cache_is_ignored(helper_factory, tmp_path):   # H7: HF_HOME, HF_HUB_CACHE from the env
    empty = tmp_path / "hf-inherited"; empty.mkdir()
    h = helper_factory(wait_ready=False, env={"HF_HOME": str(empty), "HF_HUB_CACHE": str(empty)})
    assert h.events(until="ready", timeout=90)[-1]["protocol"] == 1   # the models came from the profile's cache
LONG = ("The quarterly review covered the budget and the hiring plan and the office move and the new supplier "
        "contracts and the support backlog and the release schedule and the training sessions and the survey "
        "results and the open questions about next year that the team still has to settle this month")


def _setup(step):
    """A setup step that fails raises RuntimeError, never AssertionError: the strict xfail below counts only the bound."""
    try:
        return step()
    except AssertionError as e:
        raise RuntimeError(f"setup: {e}") from None


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="H8: stop waits behind the synth")
def test_stop_during_the_first_chunks_synth_is_acted_on_within_0_5_s(helper):   # H8, N9: one ~290-char chunk
    end = time.time() + 60
    while helper._last_state() != "listening":                        # voice-on's own speech is over
        if time.time() > end:
            raise RuntimeError("setup: never listening")
        time.sleep(0.05)
    with helper._mu:
        helper._cursor = len(helper.history)
    helper.send({"op": "speak", "id": "s1", "text": LONG, "reply": True})
    _setup(lambda: helper.events(until=lambda e: e.get("state") == "speaking", timeout=10))   # H1: before the synth
    t0 = time.time(); helper.send({"op": "stop"})
    e = _setup(lambda: helper.events(until="spoke", timeout=60))[-1]
    took = time.time() - t0
    assert e["stopped"] is True and took < 0.5, took