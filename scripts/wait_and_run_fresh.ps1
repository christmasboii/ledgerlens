# Runs the fresh test in docs/fresh_test.md: waits for AeroSurrogate's marker and a free GPU, embeds data_fresh,
# runs every system, writes runs\fresh\summary.md, unloads the models and writes the queue marker. Never stops
# another project's process.
# Stop (waiting or running): create runs\fresh\STOP. To carry on: delete STOP and start this script again.
# After $MaxHours it stops the eval, summarises what finished and still writes the marker. STOP writes no marker,
# because the marker lets the next project take the GPU.
# nvidia-smi can't report memory per process on this laptop, so "free" means no Python or Ollama job on the
# GPU and total GPU memory under $MaxUsedMB (idle is about 800 MB).
# Order: v2 and v4 take turns, 20 questions each, so a cut-short run is still paired. The refusals come before the
# baselines because the decision rule needs them and does not need the baselines.
param(
    [string]$Model = 'qwen3.5:9b',
    [string]$Gate = 'C:\ML\gpu-queue\7-aero.done',
    [string]$Marker = 'C:\ML\gpu-queue\8-ledgerlens.done',
    [string]$Dir = 'runs\fresh',
    [int]$MaxUsedMB = 1500,
    [double]$MaxHours = 3.5,   # from the start of the run, not of the waiting
    [switch]$SmokeTest   # no waiting and no questions asked: checks the commands without using the GPU
)
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:PYTHONUTF8 = '1'; $env:PYTHONUNBUFFERED = '1'
Remove-Item Env:LEDGERLENS_AGENT, Env:LEDGERLENS_SCOPE -ErrorAction SilentlyContinue
$py = '.venv\Scripts\python.exe'
$ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
$questions = 'data_fresh\questions_fresh.jsonl'
$hb = if ($SmokeTest) { "$Dir\heartbeat" } else { 'runs\wait_and_run_fresh.heartbeat' }
New-Item -ItemType Directory -Force $Dir | Out-Null
function Write-Log($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Out-File "$Dir\run.log" -Append -Encoding utf8 }
function Write-Beat($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') PID $PID $m" | Out-File $hb -Encoding utf8 }
function Test-Stop { Test-Path "$Dir\STOP" }

$mutex = New-Object System.Threading.Mutex($false, "Local\LedgerLensFresh-$($Dir -replace '\\', '_')")
try { $mine = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $mine = $true }
if (-not $mine) { Write-Log "another copy is running, PID $PID exits"; exit 0 }
if (Test-Path $Marker) { Write-Log 'already done'; exit 0 }

function Test-Ollama { try { $null = Invoke-RestMethod 'http://localhost:11434/api/version' -TimeoutSec 10; $true } catch { $false } }
$script:server = $null   # the Ollama server, only if this script started it
function Get-Blocker {
    if (-not (Test-Path $Gate)) { return "no $Gate yet" }
    $apps = nvidia-smi --query-compute-apps=process_name --format=csv,noheader
    if ($LASTEXITCODE -ne 0) { return 'nvidia-smi failed' }
    $job = $apps | Where-Object { $_ -match 'python|llama-server|ollama_llama' } | Select-Object -First 1
    if ($job) { return "GPU job: $job" }
    $used = [int](nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | Select-Object -First 1)
    if ($used -gt $MaxUsedMB) { return "GPU memory in use: $used MB" }
    if (-not (Test-Ollama)) {
        if (-not $script:server -or $script:server.HasExited) {
            $script:server = Start-Process $ollama -ArgumentList 'serve' -WindowStyle Hidden -PassThru `
                -RedirectStandardOutput "$Dir\ollama.log" -RedirectStandardError "$Dir\ollama.err"
            $null = $script:server.Handle
            Write-Log "Ollama was not running; started it (PID $($script:server.Id))"
        }
        Start-Sleep 15
        if (-not (Test-Ollama)) { return 'Ollama is not answering' }
    }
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
function Get-Count($path, $set) {
    if (-not (Test-Path $path)) { return 0 }
    return @(Select-String -Path $path -SimpleMatch "`"set`": `"$set`"").Count
}
function Invoke-Agent($version, $set, $name) {
    $env:LEDGERLENS_AGENT = $version; $env:LEDGERLENS_SCOPE = 'dev'
    $limit = if ($SmokeTest) { '0' } else { '20' }
    $r = Invoke-Step $name @('-m', 'ledgerlens.cli', '--data', 'data_fresh', 'eval', '--model', $Model, '--system', 'agent',
        '--questions', $questions, '--set', $set, '--limit', $limit, '--out', "$Dir\agent_$version.jsonl")
    Remove-Item Env:LEDGERLENS_AGENT, Env:LEDGERLENS_SCOPE
    return $r
}
# v2 and v4 take turns, 20 questions each, until both have answered the whole set.
function Invoke-Pair($set, $suffix) {
    $total = Get-Count $questions $set
    if ($total -eq 0) { return "no $set questions in $questions" }
    for ($round = 1; $round -le 200; $round++) {
        $c2 = Get-Count "$Dir\agent_v2.jsonl" $set; $c4 = Get-Count "$Dir\agent_v4.jsonl" $set
        if ($c2 -ge $total -and $c4 -ge $total) { return 'ok' }
        # After a restart one version can be ahead; let the other catch up first.
        if ($c2 -lt $total -and $c2 -le $c4) {
            $r = Invoke-Agent 'v2' $set "${set}_v2_$round$suffix"
            if ($r -ne 'ok') { return $r }
        }
        if ($c4 -lt $total) {
            $r = Invoke-Agent 'v4' $set "${set}_v4_$round$suffix"
            if ($r -ne 'ok') { return $r }
        }
        Write-Log "$set`: v2 $(Get-Count "$Dir\agent_v2.jsonl" $set), v4 $(Get-Count "$Dir\agent_v4.jsonl" $set) of $total"
        if ($SmokeTest) { return 'ok' }
    }
    return "$set did not finish in 200 rounds"
}
function Invoke-Evals($suffix) {
    foreach ($set in 'finqa', 'financebench_unused') {
        $r = Invoke-Pair $set $suffix
        if ($r -ne 'ok') { return $r }
    }
    $limit = if ($SmokeTest) { @('--limit', '0') } else { @() }
    $env:LEDGERLENS_AGENT = 'v4'   # refusals are asked in test scope, as in the earlier runs
    $r = Invoke-Step "refusals$suffix" (@('-m', 'ledgerlens.cli', '--data', 'data', 'eval', '--model', $Model, '--system', 'agent',
        '--set', 'refusal', '--out', "$Dir\refusals_v4.jsonl") + $limit)
    Remove-Item Env:LEDGERLENS_AGENT
    if ($r -ne 'ok') { return $r }
    $env:LEDGERLENS_SCOPE = 'dev'
    $r = Invoke-Step "baselines$suffix" (@('-m', 'ledgerlens.cli', '--data', 'data_fresh', 'eval', '--model', $Model,
        '--system', 'closed', 'rag', '--questions', $questions, '--set', 'finqa', 'financebench_unused',
        '--out', "$Dir\baselines.jsonl") + $limit)
    Remove-Item Env:LEDGERLENS_SCOPE
    return $r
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
Write-Log "starting; time cap $($script:deadline.ToString('HH:mm')); code $(git rev-parse --short HEAD) $(if (git status --porcelain -- src) { '(src has uncommitted changes)' }); questions sha256 $((Get-FileHash $questions).Hash.ToLower())"
$status = 'failed'
try {
    $status = 'ok'
    if (-not $SmokeTest -and -not (Test-Path "$Dir\embedded")) {
        $env:LEDGERLENS_SCOPE = 'dev'
        $status = Invoke-Step 'embed' @('-m', 'ledgerlens.cli', '--data', 'data_fresh', 'embed')
        Remove-Item Env:LEDGERLENS_SCOPE
        if ($status -eq 'ok') { New-Item -ItemType File "$Dir\embedded" | Out-Null }
    }
    if ($status -eq 'ok') { $status = Invoke-Evals '' }
    if ($status -eq 'ok') {
        # Crashed questions get one more try. The flag keeps it to one try across restarts.
        if (-not (Test-Path "$Dir\crashes_dropped")) {
            New-Item -ItemType Directory -Force "$Dir\before_retry" | Out-Null
            Copy-Item "$Dir\*.jsonl" "$Dir\before_retry"
            $status = Invoke-Step 'drop_crashes' @('scripts\fresh_results.py', $Dir, '--drop-crashes')
            if ($status -eq 'ok') { New-Item -ItemType File "$Dir\crashes_dropped" | Out-Null }
        }
        if ($status -eq 'ok') { $status = Invoke-Evals '_retry' }
    }
} catch { $status = "error: $_" }
finally {
    if (-not $SmokeTest) {
        & $ollama stop $Model 2>$null
        & $ollama stop nomic-embed-text 2>$null
        if ($script:server -and -not $script:server.HasExited) { taskkill /PID $script:server.Id /T /F | Out-Null }
    }
}
if ($status -ne 'stopped') {
    $script:deadline = (Get-Date).AddMinutes(5)
    $s = Invoke-Step 'summary' @('scripts\fresh_results.py', $Dir)
    if ($s -ne 'ok') { $status += "; $s" }
}
Write-Beat "finished: $status"
Write-Log "finished: $status"
if ($status -ne 'stopped') { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') LedgerLens fresh test, $Model`: $status" | Out-File $Marker -Encoding utf8 }
