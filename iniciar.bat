@echo off
rem Gestao OKR (MVP local): liga o sistema e abre o navegador quando ele estiver pronto.
rem Para desligar, feche esta janela ou aperte Ctrl + C.
title Gestao OKR
cd /d "%~dp0"

rem Ja esta ligado? Entao so abre o navegador.
curl.exe -s -f -o nul --max-time 2 http://127.0.0.1:8000/saude/
if not errorlevel 1 (
  echo O sistema ja esta ligado. Abrindo o navegador...
  start "" http://127.0.0.1:8000
  exit /b 0
)

if not exist ".venv\Scripts\python.exe" (
  echo Ambiente Python nao encontrado em .venv. Veja o README para a instalacao.
  goto erro
)

echo Atualizando o banco de dados...
.venv\Scripts\python.exe manage.py migrate --noinput
if errorlevel 1 goto erro

echo.
echo Ligando o sistema. O navegador abre sozinho em alguns segundos.
echo Deixe esta janela aberta enquanto usar. Endereco: http://127.0.0.1:8000
echo.
start "" /b powershell -NoProfile -Command "for ($i = 0; $i -lt 60; $i++) { curl.exe -s -f -o nul --max-time 2 http://127.0.0.1:8000/saude/; if ($LASTEXITCODE -eq 0) { Start-Process 'http://127.0.0.1:8000'; break }; Start-Sleep -Milliseconds 500 }"
.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
if errorlevel 1 goto erro
exit /b 0

:erro
echo.
echo Nao foi possivel ligar o sistema. Copie a mensagem acima e envie ao Claude.
pause
exit /b 1
