@echo off
rem One-time, by you: trust the live-check bench root so scripted sessions under it start
rem without the folder-trust question (Claude Code walks up to a trusted parent folder).
rem In the window: choose "Yes, I trust this folder", then type /exit. The window then closes.
rem Variables below change this window only.
setlocal
set ANTHROPIC_API_KEY=
for /f "delims==" %%V in ('set VOICE_LOOP_ 2^>nul') do set %%V=
if not exist "C:\dev\claude-voice-loop-bench" mkdir "C:\dev\claude-voice-loop-bench"
cd /d "C:\dev\claude-voice-loop-bench"
"%USERPROFILE%\.local\bin\claude.exe" --model haiku --permission-mode manual
endlocal
