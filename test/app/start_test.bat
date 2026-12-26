@echo off
cd /d "%~dp0"
py test_client.py
if errorlevel 1 pause
