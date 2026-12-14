param([Parameter(Mandatory)] [ValidateSet('Stop', 'Start')] [string] $Action)

$ErrorActionPreference = 'Stop'
$runtimePrefix = [IO.Path]::GetFullPath($env:AQT_INSTALL_RUNTIME).TrimEnd('\') + '\'

function Test-AqtRuntimePath([string] $Path) {
    return $Path.StartsWith($runtimePrefix, [StringComparison]::OrdinalIgnoreCase)
}

function Get-AqtWriterTask {
    $task = Get-ScheduledTask -TaskPath '\' -TaskName 'aqt-trail' -ErrorAction SilentlyContinue
    if ($task -and @($task.Actions).Count -eq 1 -and (Test-AqtRuntimePath $task.Actions.Execute)) {
        return $task
    }
}

try {
    if ($Action -eq 'Start') {
        $task = Get-AqtWriterTask
        if ($task -and $task.Settings.Enabled -and $task.State -ne 'Running') {
            Start-ScheduledTask -InputObject $task
        }
        exit 0
    }

    try {
        $task = Get-AqtWriterTask
        if ($task) {
            # A logon trigger can repeat during the install unless the task is disabled first.
            if ($task.Settings.Enabled) {
                # Record the prior state before a scheduler call can fail or time out.
                [IO.File]::WriteAllText("${env:AQT_INSTALL_HELPER}.resume", '')
                Disable-ScheduledTask -InputObject $task | Out-Null
            }
            Stop-ScheduledTask -InputObject $task | Out-Null
        }
    } catch {
        [Console]::Error.WriteLine($_.Exception.Message)
    }

    $clock = [Diagnostics.Stopwatch]::StartNew()
    do {
        $running = @(Get-CimInstance -ClassName Win32_Process | Where-Object {
            $_.ExecutablePath -and (Test-AqtRuntimePath $_.ExecutablePath)
        })
        if (!$running.Count) { exit 0 }
        Start-Sleep -Milliseconds 500
    } while ($clock.Elapsed.TotalSeconds -lt 15)

    Write-Output (($running | ForEach-Object { "$($_.Name) ($($_.ProcessId))" }) -join ', ')
    exit 3
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
