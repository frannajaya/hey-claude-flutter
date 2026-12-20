# Installs hey-claude for the current user on Windows: venv + deps, small English Vosk model,
# and a hey-claude.cmd command. Turn it on afterwards with `hey-claude on`.
#   powershell -ExecutionPolicy Bypass -File desktop\install.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Data = Join-Path $env:LOCALAPPDATA "hey-claude"
$ModelUrl = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"

$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) { $py = Get-Command python -ErrorAction SilentlyContinue }
if (-not $py) { throw "Python 3.11+ not found. Install it from python.org (tick 'Add to PATH')." }
$pyArgs = if ($py.Name -eq "py.exe") { @("-3") } else { @() }
& $py.Source @pyArgs -c "import sys; sys.exit(sys.version_info < (3, 11))"
if ($LASTEXITCODE -ne 0) { throw "Python 3.11+ required." }

New-Item -ItemType Directory -Force -Path $Data | Out-Null
$venvPy = Join-Path $Data "venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) { & $py.Source @pyArgs -m venv (Join-Path $Data "venv") }
& $venvPy -m pip install -q --upgrade vosk sounddevice pynput

$model = Join-Path $Data "model"
if (-not (Test-Path $model)) {
  Write-Host "downloading Vosk model (~40 MB)..."
  $tmp = Join-Path $env:TEMP ("hey-claude-" + [guid]::NewGuid())
  New-Item -ItemType Directory -Path $tmp | Out-Null
  Invoke-WebRequest -Uri $ModelUrl -OutFile (Join-Path $tmp "model.zip")
  Expand-Archive (Join-Path $tmp "model.zip") -DestinationPath $tmp
  Move-Item (Get-ChildItem $tmp -Directory | Select-Object -First 1).FullName $model
  Remove-Item -Recurse -Force $tmp
}

Copy-Item heyclaude.py, heyclaude_settings.py $Data -Force
$conf = Join-Path $Data "config.toml"
if (-not (Test-Path $conf)) { Copy-Item config.example.toml $conf }
Set-Content -Path (Join-Path $Data "hey-claude.cmd") -Value "@`"$venvPy`" `"$Data\heyclaude.py`" %*" -Encoding ASCII

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($userPath -notlike "*$Data*") { [Environment]::SetEnvironmentVariable("Path", "$userPath;$Data", "User") }

Write-Host ""
Write-Host "Installed. Open a new terminal, then:"
Write-Host "  1. Claude Desktop -> Settings -> set the Quick Entry dictation shortcut to Ctrl+Alt+Space"
Write-Host "     (or change 'keys' in $conf)."
Write-Host "  - Change settings:            hey-claude settings"
Write-Host "  - Try it in the foreground:   hey-claude --dry-run"
Write-Host "  - Turn it on (and at login):  hey-claude on        Turn off:  hey-claude off"
