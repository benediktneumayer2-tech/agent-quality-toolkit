param(
    [Parameter(Mandatory)] [ValidateSet('Stop', 'Start', 'Remove')] [string] $Action,
    [Parameter(Mandatory)] [string] $InstallDir
)
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $InstallDir 'runtime\aqt'
$prefix = "$runtime\"

try {
    $task = Get-ScheduledTask -TaskPath '\' -TaskName 'aqt-trail' -ErrorAction SilentlyContinue
    $writerPrograms = @((Join-Path $runtime 'aqtw.exe'), (Join-Path $runtime 'aqt.exe'))
    if ($task -and (@($task.Actions).Count -ne 1 -or $task.Actions.Execute -notin $writerPrograms -or
                    $task.Actions.Arguments -notmatch '\sserve\s*$')) {
        $task = $null
    }

    if ($Action -eq 'Start') {
        if ($task -and $task.State -ne 'Disabled') { Start-ScheduledTask -InputObject $task }
        exit 0
    }

    $wasRunning = $task -and $task.State -eq 'Running'
    if ($wasRunning) { Stop-ScheduledTask -InputObject $task }
    $clock = [Diagnostics.Stopwatch]::StartNew()
    do {
        $running = @(Get-CimInstance -ClassName Win32_Process | Where-Object {
            $_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)
        })
        if (!$running.Count) { break }
        Start-Sleep -Milliseconds 250
    } while ($clock.Elapsed.TotalSeconds -lt 6)

    if ($running.Count) {
        if ($wasRunning) { Start-ScheduledTask -InputObject $task }
        $processes = ($running | ForEach-Object { "$($_.Name) ($($_.ProcessId))" }) -join ', '
        throw "Close AQT and finish any observed sessions, then try again. AQT runtime processes still running: $processes."
    }
    if ($Action -eq 'Remove' -and $task) {
        Unregister-ScheduledTask -InputObject $task -Confirm:$false
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
