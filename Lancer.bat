@echo off
cd /d "%~dp0"
python "%~dp0summarizer.py" %*
if errorlevel 1 pause
