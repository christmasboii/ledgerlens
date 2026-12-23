# Runs kaggle/run_eval.py on the laptop, detached. Heartbeat every 15 s in runs/compare/heartbeat.txt.
# To give the GPU back: create runs/compare/STOP. It stops this run and unloads the model; rerun to resume.
$ErrorActionPreference = 'Continue'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$mutex = New-Object System.Threading.Mutex($false, 'Global\ledgerlens-compare')
if (-not $mutex.WaitOne(0)) { exit 3 }
$env:PYTHONUTF8 = '1'; $env:PYTHONUNBUFFERED = '1'
$dir = "$root\runs\compare"; $stop = "$dir\STOP"; $hb = "$dir\heartbeat.txt"
New-Item -ItemType Directory -Force "$dir\out" | Out-Null
Remove-Item $stop -ErrorAction SilentlyContinue
$py = "$root\.venv\Scripts\python.exe"
$ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
$state = 'done'
foreach ($step in @(@('embed', 'scripts\embed_reuse.py'), @('eval', 'kaggle\run_eval.py'))) {
    $p = Start-Process $py -ArgumentList $step[1] -WorkingDirectory $root -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput "$dir\$($step[0]).stdout.log" -RedirectStandardError "$dir\$($step[0]).stderr.log"
    $null = $p.Handle   # keeps ExitCode available
    while (-not $p.WaitForExit(15000)) {
        "$(Get-Date -Format s) $($step[0]) pid $($p.Id)" | Set-Content $hb
        if (Test-Path $stop) { taskkill /PID $p.Id /T /F | Out-Null; $state = 'stopped'; break }
    }
    if ($state -eq 'stopped') { break }
    if ($p.ExitCode -ne 0) { $state = "failed: $($step[0]) exit $($p.ExitCode)"; break }
}
& $ollama stop qwen3.5:9b 2>$null; & $ollama stop nomic-embed-text 2>$null
"$(Get-Date -Format s) finished: $state" | Set-Content $hb
if ($state -eq 'done') {
    "$(Get-Date -Format s) $(Get-Content "$dir\out\decision.json" -Raw)" | Set-Content 'C:\ML\gpu-queue\4-ledgerlens-improve.done'
}
$mutex.ReleaseMutex()
