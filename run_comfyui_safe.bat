@echo off
rem ComfyUI 起動 (セーフ版: SageAttention 無効 — 高速版で黒画像/エラーが出た時に使用)
cd /d D:\ComfyUI
.venv\Scripts\python.exe main.py --preview-method auto
pause
