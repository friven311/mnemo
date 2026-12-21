@echo off
chcp 65001 >nul
title Мнемокод — локальный сервер
cd /d "%~dp0"

echo === Мнемокод: локальный запуск ===
echo.

where python >nul 2>nul
if %errorlevel%==0 (
    set PY=python
) else (
    where py >nul 2>nul
    if %errorlevel%==0 (
        set PY=py
    ) else (
        echo Python не найден. Установите его с https://www.python.org/downloads/
        echo и при установке отметьте галочку "Add python.exe to PATH", затем запустите снова.
        pause
        exit /b 1
    )
)

if not exist venv (
    echo [1/3] Первый запуск: создаю окружение Python...
    %PY% -m venv venv
)

echo [2/3] Устанавливаю библиотеки (в первый раз — пара минут)...
call venv\Scripts\activate.bat
pip install -q -r requirements.txt

if exist token.txt (
    set /p BOT_TOKEN=<token.txt
    echo Токен бота подхвачен из token.txt.
)

echo [3/3] Запускаю сервер: http://localhost:8000
echo Остановка: закройте это окно или нажмите Ctrl+C
echo.
timeout /t 3 /nobreak >nul
start "" http://localhost:8000
python -m uvicorn app.main:app --port 8000

echo.
echo Сервер остановлен. Нажмите любую клавишу, чтобы закрыть окно.
pause >nul
