import os

import pytest

from helper import engines, main


def _cfg(tmp_path):
    m, v = tmp_path / "k.onnx", tmp_path / "v.bin"
    m.write_bytes(b""); v.write_bytes(b"")
    return {"kokoro_model": str(m), "kokoro_voices": str(v)}


@pytest.mark.parametrize("exc, code", [(RuntimeError("boom"), "load_failed"),
                                       (FileNotFoundError("gone.onnx"), "model_missing")])
def test_only_a_missing_file_is_model_missing(tmp_path, monkeypatch, exc, code):     # M-1
    import onnx_asr
    def load(*a, **k):
        raise exc
    monkeypatch.setattr(onnx_asr, "load_model", load)
    with pytest.raises(engines.EngineError) as ei:
        engines.Engines._load(engines.Engines.__new__(engines.Engines), _cfg(tmp_path), None, None)
    assert ei.value.code == code and str(exc) in ei.value.detail and "Parakeet" in ei.value.detail


def test_a_crash_in_the_watchdog_is_fatal(monkeypatch):                                # N-4
    seen = []
    def boom():
        raise RuntimeError("peek exploded")
    monkeypatch.setattr(main, "_peek", boom)
    monkeypatch.setattr(main, "fatal", lambda code, detail, exit_code=1: seen.append((code, detail)))
    monkeypatch.setattr(main.S, "reader_started", False)
    main.watchdog(None)
    assert seen and seen[0][0] == "helper_crashed" and "peek exploded" in seen[0][1]
