param([Parameter(Mandatory)] [ValidateSet('Stop', 'Start')] [string] $Action)

$ErrorActionPreference = 'Stop'
$runtimePrefix = [IO.Path]::GetFullPath($env:AQT_INSTALL_RUNTIME).TrimEnd('\') + '\'

function Test-AqtRuntimePath([string] $Path) {
    return $Path.StartsWith($runtimePrefix, [StringComparison]::OrdinalIgnoreCase)
}

try {
    $task = Get-ScheduledTask | Where-Object { $_.TaskPath -eq '\' -and $_.TaskName -eq 'aqt-trail' }
    if ($task -and (@($task.Actions).Count -ne 1 -or !(Test-AqtRuntimePath $task.Actions.Execute))) {
        $task = $null
    }

    if ($Action -eq 'Start') {
        if ($task) {
            if (!$task.Settings.Enabled) { $task = Enable-ScheduledTask -InputObject $task }
            if ($task.State -ne 'Running') { Start-ScheduledTask -InputObject $task }
        }
        exit 0
    }

    if ($task) {
        # A logon trigger can repeat during the install unless the task is disabled first.
        if ($task.Settings.Enabled) { Disable-ScheduledTask -InputObject $task | Out-Null }
        Stop-ScheduledTask -InputObject $task | Out-Null
    }

    $clock = [Diagnostics.Stopwatch]::StartNew()
    do {
        $running = @(Get-CimInstance -ClassName Win32_Process | Where-Object {
            $_.ExecutablePath -and (Test-AqtRuntimePath $_.ExecutablePath)
        })
        if (!$running.Count) { exit 0 }
        Start-Sleep -Milliseconds 500
    } while ($clock.Elapsed.TotalSeconds -lt 60)

    Write-Output (($running | ForEach-Object { "$($_.Name) ($($_.ProcessId))" }) -join ', ')
    exit 3
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
