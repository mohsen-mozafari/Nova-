param([Parameter(Mandatory=$true)][int]$ProcessId)
$process = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction SilentlyContinue
if (-not $process) { Write-Output "Process is already stopped."; exit 0 }
$cmd = [string]$process.CommandLine
if ($cmd -notmatch 'streamlit' -or $cmd -notmatch 'nova_app\.py') {
    Write-Error "PID does not look like the NOVA Streamlit server. Refusing to stop it."
    exit 2
}
& taskkill.exe /PID $ProcessId /T /F | Out-Null
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
exit 0
