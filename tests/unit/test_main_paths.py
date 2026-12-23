import os

from helper import main


def test_local_app_data_ignores_the_environment(monkeypatch):     # K3, M-6: a settings `env` block cannot move the lock or the log
    monkeypatch.setenv("LOCALAPPDATA", r"C:\evil")
    real = main.local_app_data()
    assert "evil" not in real.lower() and os.path.isdir(real)
    assert main.expand("%LocalAppData%/claude-voice-loop/mic.lock") == os.path.normpath(real + "/claude-voice-loop/mic.lock")
