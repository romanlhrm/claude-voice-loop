import numpy as np

from fakes import (begin_speech, end_speech, feed_speech, feed_zeros, hear, idle, make,
                   mid_play, ready, speak)
from helper.tones import tone


def test_voice_on_goes_through_the_gate():            # P9, R1
    loop, eng, out = make(); mid_play(eng, lambda: feed_speech(loop, eng, "Voice on.", seconds=0.3))   # the speaker heard by the mic
    loop.start(); idle(loop, eng, 3)
    assert out.lines()[0]["ev"] == "ready" and eng.played_texts == ["Voice on"] and out.of("text") == []
def test_speech_inside_0_4_s_after_playback_is_dropped():
    loop, eng, out = ready(); loop.on_op(speak("s1", "Hello there."))
    idle(loop, eng, 0.1); feed_speech(loop, eng, "Delete everything.", seconds=0.25); idle(loop, eng, 3)
    assert out.of("text") == []
def test_speech_after_0_4_s_is_heard():
    loop, eng, out = ready(); loop.on_op(speak("s1", "Hello there.")); idle(loop, eng, 0.5); hear(loop, eng, "Now I speak.")
    assert [t["text"] for t in out.of("text")] == ["Now I speak."]
def test_gated_frames_are_discarded_not_buffered():
    loop, eng, out = ready(); mid_play(eng, lambda: feed_speech(loop, eng, "Delete everything.", seconds=1.0))
    loop.on_op(speak("s1", "One two three. " * 10)); idle(loop, eng, 3)
    assert out.of("text") == [] and out.of("cmd") == []
def test_speak_while_paused_stays_paused():           # P40, R4
    loop, eng, out = ready(); hear(loop, eng, "Stop listening."); loop.on_op(speak("s1", "Done."))
    assert out.last("spoke")["ok"] and loop.state == "paused"
    hear(loop, eng, "Claudia is not going to let you."); assert out.of("text") == []
def test_speak_while_hearing_waits_for_the_utterance():
    loop, eng, out = ready(); begin_speech(loop, eng); loop.on_op(speak("s1", "Permission needed"))
    assert eng.played_texts == ["Voice on"]; end_speech(loop, eng, "Create a file.")
    assert [t["text"] for t in out.of("text")] == ["Create a file."] and eng.played_texts[-1] == "Permission needed"
def test_new_speak_replaces_the_playing_one():        # P14
    loop, eng, out = ready(); mid_play(eng, lambda: loop.on_op(speak("s2", "Permission needed", reply=False)))
    loop.on_op(speak("s1", "A long reply. " * 20))
    assert out.of("spoke") == [{"ev":"spoke","id":"s1","ok":True,"stopped":True}, {"ev":"spoke","id":"s2","ok":True,"stopped":False}]
def test_stop_ends_the_speech_and_reopens_the_mic():
    loop, eng, out = ready(); mid_play(eng, lambda: loop.on_op({"op":"stop"})); loop.on_op(speak("s1", "A long reply. " * 20))
    assert out.last("spoke")["stopped"] and loop.state == "listening"
def test_say_that_again_repeats_the_last_reply_only():  # P38
    loop, eng, out = ready(); loop.on_op(speak("s1", "The reply.", reply=True)); loop.on_op(speak("s2", "Permission needed", reply=False))
    hear(loop, eng, "Say that again."); assert eng.played_texts[-1] == "The reply."
def test_stop_ends_a_repeat_and_a_repeat_emits_no_spoke():   # N1
    loop, eng, out = ready(); loop.on_op(speak("s1", "A long reply. " * 20)); n = len(out.of("spoke"))
    mid_play(eng, lambda: loop.on_op({"op":"stop"})); hear(loop, eng, "Say that again.")
    assert eng.stopped_early and len(out.of("spoke")) == n and loop.state == "listening"
def test_a_long_text_is_played_to_its_last_chunk():    # R3
    loop, eng, out = ready(); text = " ".join(f"Sentence {i}." for i in range(80)); loop.on_op(speak("s1", text))
    assert " ".join(eng.played_texts[1:]) == text
def test_no_frame_for_2_s_is_no_mic():                 # P6
    loop, eng, out = ready(); loop.clock.advance(2.1); loop.tick(); assert out.last("error")["code"] == "no_mic"
def test_a_slow_synthesis_that_raises_is_not_no_mic():
    loop, eng, out = ready()

    def synth(text):
        loop.clock.advance(2.2)
        raise RuntimeError("bad synthesis")
    eng.synth = synth
    loop.on_op(speak("s1", "Hello.")); loop.tick()
    assert [e["code"] for e in out.of("error")] == ["tts_failed"] and not loop.done
def test_zero_frames_for_5_s_is_mic_silent_at_any_time():
    loop, eng, out = ready(); hear(loop, eng, "Hello."); feed_zeros(loop, eng, seconds=5.1); loop.tick()
    assert out.last("error")["code"] == "mic_silent" and loop.state != "exited"
def test_sound_after_mic_silent_sends_mic_ok_once():   # N2
    loop, eng, out = ready(); feed_zeros(loop, eng, seconds=5.1); loop.tick(); idle(loop, eng, 1)
    assert out.of("mic") == [{"ev":"mic","ok":True}]
def test_speaker_stall_reopens_the_mic():              # frames keep arriving, so this is not no_mic
    loop, eng, out = ready(); eng.stall_playback = True; loop.on_op(speak("s1", "Hello."))
    idle(loop, eng, eng.estimated("Hello.") + 5.1)
    assert out.last("spoke") == {"ev":"spoke","id":"s1","ok":False,"stopped":False}
    assert out.last("error")["code"] == "tts_failed" and loop.state == "listening"
def test_text_before_cmd_and_seq_rises_by_one():
    loop, eng, out = ready(); hear(loop, eng, "Create a file. Send it.")
    assert [(l["ev"], l["seq"]) for l in out.lines() if "seq" in l] == [("text", 1), ("cmd", 2)]
def test_tone_does_not_close_the_gate():
    loop, eng, out = ready(); loop.on_op({"op":"tone","name":"sent"}); hear(loop, eng, "Next task."); assert len(out.of("text")) == 1


# ---- controller rulings (preflight C12-C14, C17, S3) and review notes ------------

def test_a_tone_mid_speech_leaves_the_speech_alone():            # C12
    loop, eng, out = ready(); mid_play(eng, lambda: loop.on_op({"op": "tone", "name": "sent"}))
    loop.on_op(speak("s1", "A reply."))
    assert out.of("spoke") == [{"ev": "spoke", "id": "s1", "ok": True, "stopped": False}]
    assert len(eng.played_tones) == 1 and np.array_equal(eng.played_tones[0], tone("sent"))
    assert eng.played_texts[1:] == ["A reply."] and not eng.stopped_early


def test_a_stale_play_done_after_a_replace_changes_nothing():     # C13
    loop, eng, out = ready(); eng.stall_playback = True
    loop.on_op(speak("s1", "First reply.")); first = eng.tokens[-1]
    loop.on_op(speak("s2", "Second reply.")); second = eng.tokens[-1]
    assert first != second and out.of("spoke") == [{"ev": "spoke", "id": "s1", "ok": True, "stopped": True}]
    loop.on_play_done(first)
    assert loop.state == "speaking" and len(out.of("spoke")) == 1
    loop.on_play_done(second)
    assert out.last("spoke") == {"ev": "spoke", "id": "s2", "ok": True, "stopped": False}


def test_listening_is_announced_only_when_the_gate_opens():      # C14
    loop, eng, out = ready(); loop.on_op(speak("s1", "Hello there.")); end = eng.play_end
    idle(loop, eng, 1.0)
    later = [t for t in out.times("state", state="listening") if t >= end - 1e-6]
    assert later and min(later) >= end + 0.4 - 1e-6
    assert out.times("state", state="speaking")[-1] <= end


def test_no_mic_is_fatal():
    loop, eng, out = ready(); loop.clock.advance(2.1); loop.tick()
    assert loop.done and loop.exit_reason == "no_mic" and loop.state == "exited"


def test_quit_and_moved_belong_to_the_exit_actors_not_the_loop():  # final batch item 9: main.py's reader and lock re-reader
    loop, eng, out = ready(); loop.on_op({"op": "quit"})
    assert not loop.done and loop.state == "listening"
    assert not hasattr(loop, "on_moved") and not hasattr(loop, "_h_moved")


def test_a_transcript_without_words_never_becomes_a_text_line():  # Task 2 review, Minor 3
    loop, eng, out = ready(); hear(loop, eng, "...?!"); assert out.of("text") == [] and out.of("cmd") == []
    hear(loop, eng, "Send it."); assert out.of("text") == [] and [c["name"] for c in out.of("cmd")] == ["send"]


def test_a_replaced_pending_speak_is_answered():
    loop, eng, out = ready(); begin_speech(loop, eng)
    loop.on_op(speak("s1", "First.")); loop.on_op(speak("s2", "Second."))
    assert out.of("spoke") == [{"ev": "spoke", "id": "s1", "ok": True, "stopped": True}]
    end_speech(loop, eng, "Hello."); assert eng.played_texts[-1] == "Second."


# ---- fix round 1 (review of Task 5A: I1, I2, M1, M2, M3, M5) ---------------------

def test_a_slow_synth_does_not_cut_the_reply_short():             # I1
    loop, eng, out = ready(); eng.synth_delay = 6.0
    loop.on_op(speak("s1", "One. Two."))
    assert eng.played_texts[1:] == ["One.", "Two."] and out.of("error") == []
    assert out.last("spoke") == {"ev": "spoke", "id": "s1", "ok": True, "stopped": False}


def test_a_failing_play_stop_keeps_the_gate_closed_until_the_audio_ends():   # I2, clause 5
    loop, eng, out = ready(); eng.stall_playback = True; eng.stop_raises = True   # the audio keeps playing
    loop.on_op(speak("s1", "A long reply. " * 6)); idle(loop, eng, 0.3)
    loop.on_op({"op": "stop"})
    feed_speech(loop, eng, "Please delete the folder.", seconds=0.5); idle(loop, eng, 3)
    assert out.of("text") == [] and out.last("error")["code"] == "tts_failed"


def test_a_blocking_transcribe_is_not_a_missing_mic():            # M1
    loop, eng, out = ready(); eng.transcribe_delay = 2.5
    feed_speech(loop, eng, "Hello.")
    while not out.of("text"):
        loop.clock.advance(0.032); loop.on_frame(np.full(512, 0.01, dtype=np.float32))
    loop.tick()
    assert not loop.done and out.of("error") == []


def test_frames_before_start_are_dropped():                       # M2
    loop, eng, out = make(); feed_speech(loop, eng, "Before ready."); idle(loop, eng, 1)
    loop.start(); idle(loop, eng, 3)
    assert out.lines()[0]["ev"] == "ready" and out.of("text") == []


def test_a_stopped_playback_is_never_reported_done():             # M3, C13
    loop, eng, out = ready(); mid_play(eng, lambda: loop.on_op({"op": "stop"}))
    loop.on_op(speak("s1", "A long reply. " * 20))
    assert eng.tokens[-1] not in eng.done_tokens and out.last("spoke")["stopped"]


def test_the_vad_is_reset_when_the_gate_closes():                 # M5
    loop, eng, out = ready(); n = eng.vad_resets
    loop.on_op(speak("s1", "Hello.")); assert eng.vad_resets > n
def test_an_op_before_start_is_dropped_like_a_frame():           # 5B observation: no speech before `ready`
    loop, eng, out = make(); loop.on_op(speak("s1", "Hello there.")); loop.on_op({"op": "tone", "name": "sent"})
    assert eng.played_texts == [] and eng.played_tones == [] and out.lines() == []
    loop.start(); idle(loop, eng, 3); assert out.lines()[0]["ev"] == "ready"


# ---- fix round 1 (review of Task 5B: I-5) ---------------------------------------------

def test_the_gate_opens_only_after_the_speaker_latency_too():     # I-5, clause 5: the end is reported when the last sample is buffered
    loop, eng, out = ready(); eng.out_latency = 0.3
    loop.on_op(speak("s1", "Hello there.")); end = eng.play_end; idle(loop, eng, 1.5)
    later = [t for t in out.times("state", state="listening") if t >= end - 1e-6]
    assert later and min(later) >= end + 0.3 + 0.4 - 1e-6


def test_the_gate_opens_after_the_speaker_latency_after_a_stop_too():   # I-5
    loop, eng, out = ready(); eng.out_latency = 0.3; stopped = []
    mid_play(eng, lambda: (stopped.append(loop.clock.now()), loop.on_op({"op": "stop"})))
    loop.on_op(speak("s1", "A long reply. " * 20)); idle(loop, eng, 1.5)
    later = [t for t in out.times("state", state="listening") if t >= stopped[0] - 1e-6]
    assert later and min(later) >= stopped[0] + 0.3 + 0.4 - 1e-6
