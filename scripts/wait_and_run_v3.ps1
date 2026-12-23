# Waits for AeroSurrogate's marker and a free GPU, measures agent v3 on the same questions as v2, writes
# runs\v3\summary.md, unloads the model and writes the queue marker. Never stops another project's process.
# Stop (waiting or running): create runs\v3\STOP. To carry on: delete STOP and start this script again.
# After $MaxHours it stops the eval, summarises what finished and still writes the marker. STOP writes no marker,
# because the marker lets the next project take the GPU.
# nvidia-smi can't report memory per process on this laptop, so "free" means no Python or Ollama job on the
# GPU and total GPU memory under $MaxUsedMB (idle is about 800 MB).
param(
    [string]$Model = 'qwen3.5:9b',
    [string]$Gate = 'C:\ML\gpu-queue\5-aero.done',
    [string]$Marker = 'C:\ML\gpu-queue\6-ledgerlens-1h.done',
    [string]$Dir = 'runs\v3',
    [int]$MaxUsedMB = 1500,
    [double]$MaxHours = 2,   # from the start of the run, not of the waiting
    [switch]$SmokeTest   # no waiting and no questions asked: checks the commands without using the GPU
)
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:PYTHONUTF8 = '1'; $env:PYTHONUNBUFFERED = '1'; $env:LEDGERLENS_AGENT = 'v3'
$py = '.venv\Scripts\python.exe'
$ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
$hb = if ($SmokeTest) { "$Dir\heartbeat" } else { 'runs\wait_and_run_v3.heartbeat' }
New-Item -ItemType Directory -Force $Dir | Out-Null
function Write-Log($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Out-File "$Dir\run.log" -Append -Encoding utf8 }
function Write-Beat($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') PID $PID $m" | Out-File $hb -Encoding utf8 }
function Test-Stop { Test-Path "$Dir\STOP" }

$mutex = New-Object System.Threading.Mutex($false, "Local\LedgerLensV3-$($Dir -replace '\\', '_')")
try { $mine = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $mine = $true }
if (-not $mine) { Write-Log "another copy is running, PID $PID exits"; exit 0 }
if (Test-Path $Marker) { Write-Log 'already done'; exit 0 }

function Get-Blocker {
    if (-not (Test-Path $Gate)) { return "no $Gate yet" }
    $apps = nvidia-smi --query-compute-apps=process_name --format=csv,noheader
    if ($LASTEXITCODE -ne 0) { return 'nvidia-smi failed' }
    $job = $apps | Where-Object { $_ -match 'python|llama-server|ollama_llama' } | Select-Object -First 1
    if ($job) { return "GPU job: $job" }
    $used = [int](nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | Select-Object -First 1)
    if ($used -gt $MaxUsedMB) { return "GPU memory in use: $used MB" }
    try { $null = Invoke-RestMethod 'http://localhost:11434/api/version' -TimeoutSec 10 } catch { return 'Ollama is not running' }
    return $null
}

# Runs python; returns 'ok', 'stopped' or an error. Checks STOP every 10 s and beats every minute.
function Invoke-Step($name, $argList) {
    Write-Log "$name started"
    $p = Start-Process $py -ArgumentList $argList -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput "$Dir\$name.log" -RedirectStandardError "$Dir\$name.err"
    $null = $p.Handle
    $n = 0
    while (-not $p.WaitForExit(10000)) {
        if (($n++ % 6) -eq 0) { Write-Beat "running $name" }
        if (Test-Stop) { taskkill /PID $p.Id /T /F | Out-Null; Write-Log "$name stopped"; return 'stopped' }
        if ((Get-Date) -ge $script:deadline) { taskkill /PID $p.Id /T /F | Out-Null; Write-Log "$name hit the time cap"; return 'time cap' }
    }
    $r = if ($p.ExitCode -eq 0) { 'ok' } else { "$name exit code $($p.ExitCode): " + ((Get-Content "$Dir\$name.err" -Tail 1) -join ' ') }
    Write-Log "$name $r"
    return $r
}
function Invoke-Evals($suffix) {
    $common = @('--model', $Model, '--system', 'agent')
    if ($SmokeTest) { $common += @('--limit', '0') }
    $test = @('-m', 'ledgerlens.cli', '--data', 'data', 'eval') + $common + @('--out', "$Dir\test_v3.jsonl", '--set')
    $r = Invoke-Step "test_fb$suffix" ($test + 'financebench')   # most useful comparison first
    if ($r -ne 'ok') { return $r }
    $env:LEDGERLENS_SCOPE = 'dev'
    $r = Invoke-Step "practice$suffix" (@('-m', 'ledgerlens.cli', '--data', 'data_dev', 'eval') + $common +
        @('--questions', 'data_dev/dev_questions.jsonl', '--out', "$Dir\practice_v3.jsonl"))
    Remove-Item Env:LEDGERLENS_SCOPE
    if ($r -ne 'ok') { return $r }
    return Invoke-Step "test_rest$suffix" ($test + @('xbrl', 'refusal'))
}

Write-Log "waiting (PID $PID) for $Gate and a free GPU"
$last = ''; $next = Get-Date
while (-not $SmokeTest) {
    if (Test-Stop) { Write-Beat 'stopped'; Write-Log 'STOP found while waiting'; exit 0 }
    if ((Get-Date) -ge $next) {
        $why = Get-Blocker
        if (-not $why) { break }
        if ($why -ne $last) { Write-Log "waiting: $why"; $last = $why }
        $next = (Get-Date).AddMinutes(2)
    }
    Write-Beat "waiting: $last"
    Start-Sleep 30
}
$script:deadline = (Get-Date).AddHours($MaxHours)
Write-Log "starting; time cap $($script:deadline.ToString('HH:mm')); code $(git rev-parse --short HEAD) $(if (git status --porcelain -- src) { '(src has uncommitted changes)' })"
$status = 'failed'
try {
    $status = Invoke-Evals ''
    if ($status -eq 'ok') {
        # Crashed questions get one more try, as for v2. The flag keeps it to one try across restarts.
        if (-not (Test-Path "$Dir\crashes_dropped")) {
            $status = Invoke-Step 'drop_crashes' @('scripts\v3_results.py', 'drop-crashes', $Dir)
            if ($status -eq 'ok') { New-Item -ItemType File "$Dir\crashes_dropped" | Out-Null }
        }
        if ($status -eq 'ok') { $status = Invoke-Evals '_retry' }
    }
} catch { $status = "error: $_" }
finally {
    & $ollama stop $Model 2>$null
    & $ollama stop nomic-embed-text 2>$null
}
if ($status -ne 'stopped') {
    $script:deadline = (Get-Date).AddMinutes(5)
    $s = Invoke-Step 'summary' @('scripts\v3_results.py', 'summary', $Dir, 'runs\compare\out')
    if ($s -ne 'ok') { $status += "; $s" }
}
Write-Beat "finished: $status"
Write-Log "finished: $status"
if ($status -ne 'stopped') { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') agent v3, $Model`: $status" | Out-File $Marker -Encoding utf8 }
