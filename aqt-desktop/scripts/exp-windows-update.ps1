param(
    [Parameter(Mandatory)] [ValidateSet('fresh', 'upgrade')] [string] $Trial,
    [Parameter(Mandatory)] [string] $Installer
)
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'This experiment installs into the current Windows user profile and requires a GitHub-hosted runner.'
}

Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

public static class AqtUpdateEvidence {
    private delegate bool VisitWindow(IntPtr window, IntPtr data);
    [DllImport("user32.dll")] private static extern bool EnumWindows(VisitWindow visit, IntPtr data);
    [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr window, VisitWindow visit, IntPtr data);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr SendMessageTimeout(IntPtr window, uint message, IntPtr capacity,
        StringBuilder text, uint flags, uint timeout, out IntPtr result);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe, out uint pid);

    public static uint PipeServerPid(SafePipeHandle pipe) {
        if (!GetNamedPipeServerProcessId(pipe, out uint pid)) throw new Win32Exception();
        return pid;
    }

    public static string[] InstallerText(uint pid) {
        var lines = new List<string>();
        VisitWindow read = (window, data) => {
            if (IsWindowVisible(window)) {
                var text = new StringBuilder(2048);
                SendMessageTimeout(window, 0x000D, (IntPtr)text.Capacity, text, 2, 50, out _);
                if (text.Length > 0) lines.Add(text.ToString().Trim());
            }
            return true;
        };
        EnumWindows((window, data) => {
            GetWindowThreadProcessId(window, out uint owner);
            if (owner == pid && IsWindowVisible(window)) {
                read(window, data);
                EnumChildWindows(window, read, data);
            }
            return true;
        }, IntPtr.Zero);
        return lines.ToArray();
    }
}
'@

function Invoke-Installer([string] $File, [string] $Arguments) {
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $process = Start-Process -FilePath $File -ArgumentList $Arguments -PassThru
    $messages = [Collections.Generic.HashSet[string]]::new()
    while (!$process.WaitForExit(500)) {
        foreach ($line in [AqtUpdateEvidence]::InstallerText($process.Id)) {
            if ($line -and $messages.Count -lt 80 -and $messages.Add($line)) { Write-Host "NSIS: $line" }
        }
        if ($clock.Elapsed.TotalSeconds -ge 180) { break }
    }
    $timedOut = !$process.HasExited
    $code = if (!$timedOut) { $process.ExitCode }
    if ($timedOut) {
        Write-Host 'Installer still running after 180 seconds. Stopping the installer process on this runner.'
        Stop-Process -InputObject $process -ErrorAction SilentlyContinue
        if (!$process.WaitForExit(5000)) { throw 'Could not stop the timed-out installer process' }
    }
    $result = [ordered]@{
        arguments = $Arguments
        exit_code = $code
        timed_out = $timedOut
        seconds = [Math]::Round($clock.Elapsed.TotalSeconds, 2)
        window_text = @($messages)
    }
    Write-Host (ConvertTo-Json -InputObject $result -Compress)
    return $result
}

function Get-InstallEntry {
    Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall' | Get-ItemProperty |
        Where-Object { $_.DisplayName -like 'Agent Quality Toolkit*' } | Select-Object -First 1
}

function Get-TaskWriter([string] $Executable) {
    Get-CimInstance -ClassName Win32_Process -Filter "Name = 'aqtw.exe'" |
        Where-Object { $_.ExecutablePath -eq $Executable -and $_.CommandLine -match '\sserve\s*$' } |
        ForEach-Object {
            [ordered]@{
                pid = $_.ProcessId
                started = $_.CreationDate.ToUniversalTime().ToString('o')
                session = $_.SessionId
                path = $_.ExecutablePath
            }
        }
}

# Talk to the original named pipe outside the installed runtime, which may be partially overwritten.
function Read-WriterPing([string] $PipeName) {
    $pipe = [IO.Pipes.NamedPipeClientStream]::new('.', $PipeName, [IO.Pipes.PipeDirection]::InOut,
        [IO.Pipes.PipeOptions]::Asynchronous, [Security.Principal.TokenImpersonationLevel]::Identification)
    try {
        $pipe.Connect(1200)
        $serverPid = [AqtUpdateEvidence]::PipeServerPid($pipe.SafePipeHandle)
        $payload = [Text.Encoding]::UTF8.GetBytes('{"op":"ping"}' + "`n")
        $pipe.Write($payload, 0, $payload.Length)
        $reader = [IO.StreamReader]::new($pipe)
        $read = $reader.ReadLineAsync()
        if (!$read.Wait(2500)) { throw 'Writer did not answer within 2.5 seconds' }
        $reply = ConvertFrom-Json -InputObject $read.Result
        if (!$reply.ok -or !$reply.version) { throw "Writer ping rejected ($($reply.code))" }
        return @{ version = $reply.version; pid = $serverPid }
    } catch {
        return @{ version = $null; pid = $null; error = $_.Exception.Message }
    } finally {
        $pipe.Dispose()
    }
}

$work = Join-Path $env:RUNNER_TEMP 'aqt-update'
$null = New-Item -ItemType Directory -Force -Path $work
$env:XDG_CONFIG_HOME = Join-Path $work 'config'
$env:XDG_STATE_HOME = Join-Path $work 'state'
Remove-Item Env:PYTHONPATH, Env:PYTHONHOME, Env:PYTHONUTF8 -ErrorAction SilentlyContinue
$evidence = [ordered]@{ trial = $Trial; installer_sha256 = (Get-FileHash -LiteralPath $Installer).Hash }

try {
    $initialInstaller = $Installer
    $initialVersion = '0.5.0'
    if ($Trial -eq 'upgrade') {
        $initialInstaller = Join-Path $work 'aqt-desktop_0.4.0_x64-setup.exe'
        $initialVersion = '0.4.0'
        Invoke-WebRequest -Uri 'https://github.com/benediktneumayer2-tech/agent-quality-toolkit/releases/download/v0.4.0/aqt-desktop_0.4.0_x64-setup.exe' `
            -OutFile $initialInstaller -TimeoutSec 90
        $evidence.initial_installer_sha256 = (Get-FileHash -LiteralPath $initialInstaller).Hash
    }
    $evidence.install = Invoke-Installer $initialInstaller '/S'
    $entry = Get-InstallEntry
    if ($evidence.install.timed_out -or $evidence.install.exit_code -ne 0 -or !$entry) {
        throw 'The initial per-user installation failed'
    }
    $root = Split-Path $entry.UninstallString.Trim('"')
    $runtime = Join-Path $root 'runtime\aqt'
    $cli = Join-Path $runtime 'aqt.exe'
    $quiet = Join-Path $runtime 'aqtw.exe'
    $version = & $cli --version
    if ($LASTEXITCODE -ne 0 -or $version -ne "agent-quality-toolkit $initialVersion (commands aqt and aqt-toolkit)") {
        throw "Expected the installed CLI to be $initialVersion, got $version"
    }
    $evidence.install_location = $root
    Write-Host "Installed $version per user in $root"

    if ($Trial -eq 'upgrade') {
        $env:Path = "$runtime;$env:Path"
        & $cli setup --yes
        $evidence.setup_exit_code = $LASTEXITCODE
        $task = Get-ScheduledTask -TaskPath '\' -TaskName 'aqt-trail'
        if ($task.Actions.Execute -ne $quiet -or $task.Actions.Arguments -notmatch '\sserve\s*$' -or
            $task.Triggers.CimClass.CimClassName -notcontains 'MSFT_TaskLogonTrigger') {
            throw 'Setup did not register the expected logon task for the installed aqtw.exe'
        }
        $evidence.task_action = "$($task.Actions.Execute) $($task.Actions.Arguments)"
        $evidence.manual_task_run = !(Get-TaskWriter $quiet)
        if ($evidence.manual_task_run) {
            Write-Host 'No logon occurred after setup. Starting the registered task with schtasks /Run.'
            schtasks.exe /Run /TN aqt-trail
            if ($LASTEXITCODE -ne 0) { throw 'schtasks /Run failed' }
        }
        $ready = [Diagnostics.Stopwatch]::StartNew()
        do {
            $beforeProcesses = @(Get-TaskWriter $quiet)
            if ($beforeProcesses.Count) { break }
            Start-Sleep -Seconds 1
        } while ($ready.Elapsed.TotalSeconds -lt 30)
        if (!$beforeProcesses.Count) { throw 'The task did not launch the installed aqtw.exe' }
        $status = & $cli trail status --json | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0 -or $status.socket -notmatch '^\\\\\.\\pipe\\(aqt-trail-[0-9a-f]+)$') {
            throw 'Could not discover the trail named pipe from aqt trail status --json'
        }
        $pipeName = $Matches[1]
        do {
            $evidence.before = Read-WriterPing $pipeName
            if ($evidence.before.version) { break }
            Start-Sleep -Seconds 1
        } while ($ready.Elapsed.TotalSeconds -lt 30)
        $oldWriter = $beforeProcesses | Where-Object { $_.pid -eq $evidence.before.pid } | Select-Object -First 1
        Write-Host "Writer before update: $(ConvertTo-Json -Compress -InputObject $evidence.before)"
        if ($evidence.before.version -ne '0.4.0' -or !$oldWriter) {
            throw 'The named pipe did not answer from the installed 0.4.0 aqtw.exe'
        }
        $evidence.old_writer = $oldWriter
        # tauri-plugin-updater 2.14.1 default passive mode, with restart and no app arguments.
        $evidence.update = Invoke-Installer $Installer '/P /UPDATE /R /ARGS'

        $evidence.after_immediate = Read-WriterPing $pipeName
        $evidence.after = $evidence.after_immediate
        $settle = [Diagnostics.Stopwatch]::StartNew()
        while ($evidence.after.version -ne '0.5.0' -and $settle.Elapsed.TotalSeconds -lt 20) {
            Start-Sleep -Seconds 1
            $evidence.after = Read-WriterPing $pipeName
        }
        $evidence.writer_processes_after = @(Get-TaskWriter $quiet)
        $evidence.old_writer_running = [bool]($evidence.writer_processes_after |
            Where-Object { $_.pid -eq $oldWriter.pid -and $_.started -eq $oldWriter.started })
        $task = Get-ScheduledTask -TaskPath '\' -TaskName 'aqt-trail' -ErrorAction SilentlyContinue
        $evidence.task_state_after = if ($task) { $task.State.ToString() }
        $entry = Get-InstallEntry
        $evidence.registry_version_after = if ($entry) { $entry.DisplayVersion }
        $evidence.registry_path_after = if ($entry) { Split-Path $entry.UninstallString.Trim('"') }
        Write-Host "Writer after update: $(ConvertTo-Json -Compress -InputObject $evidence.after)"
        Write-Host "Original writer still running: $($evidence.old_writer_running)"
    }
    $evidence.files = @(Get-ChildItem -LiteralPath $root -Recurse -File -Force | ForEach-Object {
        [ordered]@{
            path = [IO.Path]::GetRelativePath($root, $_.FullName).Replace('\', '/')
            sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash
        }
    })
    Write-Host "Hashed $($evidence.files.Count) installed files"
} catch {
    $evidence.error = $_.Exception.Message
    throw
} finally {
    ConvertTo-Json -InputObject $evidence -Depth 8 | Set-Content -Path evidence.json -Encoding utf8
}
