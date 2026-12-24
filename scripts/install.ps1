# Run from the project folder:  powershell -ExecutionPolicy Bypass -File scripts\install.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
foreach ($id in "Python.Python.3.12", "Gyan.FFmpeg", "DenoLand.Deno", "Ollama.Ollama") {
    winget install --id $id -e --accept-package-agreements --accept-source-agreements
}
$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -r requirements.txt
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    .\.venv\Scripts\python -m pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
}
ollama pull qwen3.5:4b
.\.venv\Scripts\python -m shorts doctor
