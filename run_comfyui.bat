@echo off
rem ComfyUI 起動 (高速版: SageAttention 有効)
cd /d D:\ComfyUI
.venv\Scripts\python.exe main.py --use-sage-attention --preview-method auto
pause
