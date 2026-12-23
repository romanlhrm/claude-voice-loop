@echo off
setlocal
set ANTHROPIC_API_KEY=
set VOICE_LOOP_TEST=
set VOICE_LOOP_HELPER=
set VOICE_LOOP_AUDIO_DIR=
set VOICE_LOOP_EVENT_LOG=
for %%I in ("%~dp0..\addon") do claude --plugin-dir "%%~fI" %*
