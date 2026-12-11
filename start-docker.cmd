@echo off
cd /d "%~dp0"
python scripts\setup-docker.py
if errorlevel 1 exit /b 1
docker compose --env-file .env.docker up -d --build --wait --wait-timeout 240
if errorlevel 1 exit /b 1
echo Aplikasi: http://127.0.0.1:3001
echo pgAdmin: http://127.0.0.1:5052
pause
