# GPU queue step 3: wait for the recommender's marker and a free GPU, run the (resumable) eval,
# unload the model, then write the marker the next project waits for. Never stops another project's process.
param([string]$Model = 'qwen3.5:9b', [string]$Queue = 'C:\ML\gpu-queue')
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:PYTHONUTF8 = '1'
$ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
New-Item -ItemType Directory -Force runs | Out-Null
function Write-Log($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Out-File runs\wait_and_eval.log -Append -Encoding utf8 }

Write-Log "waiting (PID $PID) for $Queue\2-recommender.done"
while ($true) {
    if (Test-Path "$Queue\2-recommender.done") {
        $apps = nvidia-smi --query-compute-apps=process_name --format=csv,noheader
        # Desktop apps are always listed; GPU jobs here are Python or a loaded Ollama model.
        if ($LASTEXITCODE -eq 0 -and -not ($apps | Where-Object { $_ -match 'python|llama' })) { break }
    }
    Start-Sleep 60
}
Write-Log 'GPU free, starting eval'
$status = 'failed to start'
try {
    $p = Start-Process .venv\Scripts\python.exe -ArgumentList '-u', '-m', 'ledgerlens.cli', 'eval', '--model', $Model `
        -WindowStyle Hidden -PassThru -RedirectStandardOutput runs\eval.log -RedirectStandardError runs\eval.err
    $null = $p.Handle
    $p.WaitForExit()
    $status = if ($p.ExitCode -eq 0) { 'ok' } else { "eval exit code $($p.ExitCode): " + ((Get-Content runs\eval.err -Tail 1) -join ' ') }
} catch { $status = "error: $_" }
finally {
    & $ollama stop $Model 2>$null
    & $ollama stop nomic-embed-text 2>$null
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Model $status" | Out-File "$Queue\3-ledgerlens-eval.done" -Encoding utf8
    Write-Log "done: $status"
}
