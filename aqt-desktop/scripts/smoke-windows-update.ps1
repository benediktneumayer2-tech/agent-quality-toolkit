# This installs and updates a per-user copy of AQT and registers its logon task on a disposable runner.
param(
    [Parameter(Mandatory)] [string] $Installer,
    [Parameter(Mandatory)] [ValidateSet('updater', 'manual-reinstall', 'helper-failure')] [string] $Trial
)
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'The Windows update smoke requires a GitHub-hosted Windows runner.'
}

Add-Type -TypeDefinition @'
using System.Runtime.InteropServices;
using System;
using System.Text;
using Microsoft.Win32.SafeHandles;

public static class AqtUpdateSmoke {
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe, out uint pid);

    private delegate bool VisitWindow(IntPtr window, IntPtr data);
    [DllImport("user32.dll")] private static extern bool EnumWindows(VisitWindow visit, IntPtr data);
    [DllImport("user32.dll")] private static extern IntPtr GetWindow(IntPtr window, uint command);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("user32.dll")] private static extern IntPtr GetDlgItem(IntPtr window, int id);
    [DllImport("user32.dll")] private static extern bool PostMessageW(IntPtr window, uint message, IntPtr wparam, IntPtr lparam);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string className, string title);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr SendMessage(IntPtr window, uint message, IntPtr wparam, StringBuilder text);

    public static IntPtr FindDialog(uint installerPid, int button, int otherButton) {
        const uint GW_OWNER = 4;
        var dialog = IntPtr.Zero;
        EnumWindows((window, data) => {
            GetWindowThreadProcessId(window, out uint windowPid);
            // The main installer window also has an IDOK button. NSIS owns its message boxes.
            if (windowPid != installerPid || !IsWindowVisible(window) || GetWindow(window, GW_OWNER) == IntPtr.Zero ||
                !IsWindowVisible(GetDlgItem(window, button)) ||
                (otherButton != 0 && !IsWindowVisible(GetDlgItem(window, otherButton)))) return true;
            dialog = window;
            return false;
        }, IntPtr.Zero);
        return dialog;
    }

    public static string MessageText(IntPtr dialog) {
        var text = new StringBuilder(512);
        var label = FindWindowEx(dialog, IntPtr.Zero, "Static", null);
        while (label != IntPtr.Zero) {
            // Read the message from the other process with WM_GETTEXT.
            if (SendMessage(label, 0x000D, (IntPtr)text.Capacity, text) != IntPtr.Zero) return text.ToString();
            label = FindWindowEx(dialog, label, "Static", null);
        }
        return "";
    }

    public static bool ClickButton(IntPtr dialog, int button) {
        // WM_COMMAND with the dialog button's ID.
        return PostMessageW(dialog, 0x0111, (IntPtr)button, GetDlgItem(dialog, button));
    }

    public static bool ClickRetry(IntPtr dialog) {
        return ClickButton(dialog, 4);
    }
}
'@

function Invoke-Installer([string] $File, [string] $Arguments, [scriptblock] $DuringRun) {
    $process = Start-Process -FilePath $File -ArgumentList $Arguments -PassThru
    try {
        if ($DuringRun) { & $DuringRun $process }
        # Wait for the installer itself. /R can leave the relaunched desktop app running.
        if (!$process.WaitForExit(180000)) {
            throw "$Arguments did not finish in 180 seconds"
        }
        Write-Host "$Arguments exited $($process.ExitCode)"
        return $process.ExitCode
    } finally {
        if (!$process.HasExited) { $process.Kill(); $process.WaitForExit() }
        $process.Dispose()
    }
}

function Invoke-WithConstrainedPowerShell([scriptblock] $Run) {
    $previousMachinePolicy = [Environment]::GetEnvironmentVariable('__PSLockdownPolicy', 'Machine')
    $previousProcessPolicy = $env:__PSLockdownPolicy
    try {
        # PowerShell's test switch makes the helper command fail when it tries to read its script.
        [Environment]::SetEnvironmentVariable('__PSLockdownPolicy', '4', 'Machine')
        $env:__PSLockdownPolicy = '4'
        foreach ($system in 'System32', 'SysWOW64') {
            $powershell = Join-Path $env:WINDIR "$system\WindowsPowerShell\v1.0\powershell.exe"
            $mode = & $powershell -NoProfile -NonInteractive -Command '$ExecutionContext.SessionState.LanguageMode'
            if ($LASTEXITCODE -ne 0 -or $mode -ne 'ConstrainedLanguage') {
                throw "$system Windows PowerShell did not enter ConstrainedLanguage"
            }
        }
        Write-Host 'Both Windows PowerShell hosts report ConstrainedLanguage'
        & $Run
    } finally {
        $env:__PSLockdownPolicy = $previousProcessPolicy
        [Environment]::SetEnvironmentVariable('__PSLockdownPolicy', $previousMachinePolicy, 'Machine')
    }
}

function Wait-InstallerDialog([Diagnostics.Process] $InstallerProcess, [int] $Button, [int] $OtherButton = 0) {
    $deadline = (Get-Date).AddSeconds(110)
    do {
        $dialog = [AqtUpdateSmoke]::FindDialog($InstallerProcess.Id, $Button, $OtherButton)
        if ($dialog -ne [IntPtr]::Zero) { return $dialog }
    } while (!$InstallerProcess.WaitForExit(250) -and (Get-Date) -lt $deadline)
    return [IntPtr]::Zero
}

function Wait-RetryDialog([Diagnostics.Process] $InstallerProcess) {
    $dialog = Wait-InstallerDialog $InstallerProcess 4 2
    if ($dialog -eq [IntPtr]::Zero) { throw 'Expected a Retry/Cancel dialog' }
    return $dialog
}

function Start-SessionStandIn([string] $File) {
    Copy-Item -LiteralPath (Join-Path $env:WINDIR 'System32\ping.exe') -Destination $File
    Start-Process -FilePath $File -ArgumentList '-t 127.0.0.1' -WindowStyle Hidden -PassThru
}

function Get-InstallEntry {
    $path = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Agent Quality Toolkit'
    if (Test-Path -LiteralPath $path) { Get-ItemProperty -LiteralPath $path }
}

function Get-InstallRoot([string] $Version) {
    $entry = Get-InstallEntry
    if (!$entry -or $entry.DisplayVersion -ne $Version) {
        throw "Expected a per-user install of $Version, found $($entry.DisplayVersion)"
    }
    return Split-Path $entry.UninstallString.Trim('"')
}

function Get-InstalledFiles([string] $Root) {
    Get-ChildItem -LiteralPath $Root -Recurse -File -Force | ForEach-Object {
        [pscustomobject]@{
            Path = [IO.Path]::GetRelativePath($Root, $_.FullName)
            SHA256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash
        }
    }
}

function Assert-SameFiles($Expected, $Actual) {
    $differences = @(Compare-Object $Expected $Actual -Property Path, SHA256 -CaseSensitive)
    if ($differences.Count) {
        $differences | Select-Object -First 20 | Format-Table -AutoSize | Out-Host
        throw "$($differences.Count) differences in installed path and SHA-256 pairs (<= expected, => actual)"
    }
    Write-Host "Matched all $($Expected.Count) installed files by path and SHA-256"
}

function Get-PackageVersions([string] $Cli) {
    $status = & $Cli status --json | ConvertFrom-Json -AsHashtable
    # The disposable runner has no personal signer enrolled.
    if ($LASTEXITCODE -notin 0, 1) { throw "aqt status exited $LASTEXITCODE" }
    $packages = $status.checks | Where-Object id -eq 'packages'
    if ($packages.result -ne 'ok' -or !$packages.data.versions.Count) { throw 'Package check failed' }
    return $packages.data.versions
}

function Read-WriterPing([string] $PipeName) {
    $pipe = [IO.Pipes.NamedPipeClientStream]::new('.', $PipeName, [IO.Pipes.PipeDirection]::InOut,
        [IO.Pipes.PipeOptions]::Asynchronous, [Security.Principal.TokenImpersonationLevel]::Identification)
    try {
        $pipe.Connect(1200)
        [uint32] $serverPid = 0
        if (![AqtUpdateSmoke]::GetNamedPipeServerProcessId($pipe.SafePipeHandle, [ref] $serverPid)) {
            throw 'Could not identify the writer process'
        }
        $payload = [Text.Encoding]::UTF8.GetBytes('{"op":"ping"}' + "`n")
        $pipe.Write($payload, 0, $payload.Length)
        $reader = [IO.StreamReader]::new($pipe)
        $read = $reader.ReadLineAsync()
        if (!$read.Wait(2500)) { throw 'Writer ping timed out' }
        $reply = ConvertFrom-Json -InputObject $read.Result
        if (!$reply.ok -or !$reply.version) { throw 'Writer rejected ping' }
        return @{ Version = $reply.version; ProcessId = $serverPid }
    } finally {
        $pipe.Dispose()
    }
}

function Get-WriterTask {
    Get-ScheduledTask -TaskPath '\' -TaskName 'aqt-trail'
}

function Wait-TaskWriter([string] $PipeName, [string] $WriterExe, [string] $Version, [int] $PreviousPid = 0) {
    $clock = [Diagnostics.Stopwatch]::StartNew()
    do {
        try {
            $ping = Read-WriterPing $PipeName
            $observed = "$($ping.Version) (PID $($ping.ProcessId))"
        } catch {
            $ping = $null
            $observed = $_.Exception.Message
        }
        if ($ping.Version -eq $Version -and $ping.ProcessId -ne $PreviousPid) {
            $task = Get-WriterTask
            $writer = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $($ping.ProcessId)"
            if ($task.Settings.Enabled -and $task.State -eq 'Running' -and
                $writer.ExecutablePath -eq $WriterExe -and $writer.CommandLine -match '\sserve\s*$') {
                Write-Host "Enabled logon task writer answered ping with $observed"
                return $ping.ProcessId
            }
        }
        Start-Sleep -Milliseconds 500
    } while ($clock.Elapsed.TotalSeconds -lt 30)
    throw "Expected a new $Version writer from the enabled logon task, observed $observed"
}

function Get-WriterStarts([string] $Cli) {
    $records = & $Cli trail list --type trail.event --action service.start --json
    if ($LASTEXITCODE -ne 0) { throw "aqt trail list exited $LASTEXITCODE" }
    $records | ForEach-Object { ConvertFrom-Json -InputObject $_ }
}

$work = Join-Path $env:RUNNER_TEMP 'aqt-update'
$null = New-Item -ItemType Directory -Force -Path $work
$env:XDG_CONFIG_HOME = Join-Path $work 'config'
$env:XDG_STATE_HOME = Join-Path $work 'state'
Remove-Item Env:PYTHONPATH, Env:PYTHONHOME, Env:PYTHONUTF8 -ErrorAction SilentlyContinue
$baselineVersion = '0.4.0'
$version = (Get-Content -LiteralPath "$PSScriptRoot/../src-tauri/tauri.conf.json" -Raw | ConvertFrom-Json).version

# (f) Disable script files by machine policy for both the fresh install and the updater trial.
if ($Trial -eq 'updater') {
    $policy = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\PowerShell'
    $null = New-Item -Path $policy -Force
    $null = New-ItemProperty -Path $policy -Name 'EnableScripts' -PropertyType DWord -Value 0 -Force
    foreach ($system in 'System32', 'SysWOW64') {
        $powershell = Join-Path $env:WINDIR "$system\WindowsPowerShell\v1.0\powershell.exe"
        $effectivePolicy = & $powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command 'Get-ExecutionPolicy -Scope MachinePolicy'
        if ($LASTEXITCODE -ne 0 -or $effectivePolicy -ne 'Restricted') {
            throw "$system Windows PowerShell did not see the disabled script policy"
        }
    }
    Write-Host 'Windows PowerShell machine policy is Restricted'
}

# Use the same install location and artifact for the fresh and upgraded file lists.
if (Get-InstallEntry) { throw 'The runner already has AQT installed' }
if ((Invoke-Installer $Installer '/S') -ne 0) { throw 'Fresh install failed' }
$freshRoot = Get-InstallRoot $version
$freshFiles = @(Get-InstalledFiles $freshRoot)
if (!$freshFiles.Count) { throw 'Fresh install has no files' }
if ((Invoke-Installer (Join-Path $freshRoot 'uninstall.exe') '/S') -ne 0) { throw 'Fresh uninstall failed' }
$deadline = (Get-Date).AddSeconds(30)
while ((Get-InstallEntry) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
if ((Get-InstallEntry) -or ((Test-Path -LiteralPath $freshRoot) -and (Get-InstalledFiles $freshRoot))) {
    throw 'Fresh install was not completely removed before installing v0.4.0'
}

$oldInstaller = Join-Path $work 'aqt-desktop_0.4.0_x64-setup.exe'
Invoke-WebRequest -Uri 'https://github.com/benediktneumayer2-tech/agent-quality-toolkit/releases/download/v0.4.0/aqt-desktop_0.4.0_x64-setup.exe' `
    -OutFile $oldInstaller -TimeoutSec 90
if ((Get-FileHash -LiteralPath $oldInstaller -Algorithm SHA256).Hash -ne
    '8b3920754fa281ed5f92a9db1dc03633d750aac7e4bf29cc26e18f699d2277c6') {
    throw 'The published v0.4.0 installer hash changed'
}
if ((Invoke-Installer $oldInstaller '/S') -ne 0) { throw 'v0.4.0 install failed' }
$root = Get-InstallRoot $baselineVersion
if ($root -ne $freshRoot) { throw 'Fresh and upgrade installations used different directories' }
$runtime = Join-Path $root 'runtime\aqt'

if ($Trial -eq 'updater') {
    # (i) An AQT install entry alone cannot identify a replacement folder at the runtime path.
    $savedRuntime = "${runtime}.before-foreign-test"
    Move-Item -LiteralPath $runtime -Destination $savedRuntime
    $null = New-Item -ItemType Directory -Path $runtime
    $foreignFile = Join-Path $runtime 'keep.txt'
    Set-Content -LiteralPath $foreignFile -Value 'Unrelated files belong here.'
    $foreignFiles = @(Get-InstalledFiles $runtime)
    $observed = @{ Message = '' }
    $code = Invoke-Installer $Installer '/P /UPDATE' -DuringRun {
        param($pending)
        $dialog = Wait-InstallerDialog $pending 1
        if ($dialog -eq [IntPtr]::Zero) {
            if (!$pending.HasExited) { throw 'Expected an installer message about the foreign runtime' }
            return
        }
        $observed.Message = [AqtUpdateSmoke]::MessageText($dialog)
        Write-Host "Installer displayed '$($observed.Message)'"
        if (![AqtUpdateSmoke]::ClickButton($dialog, 1)) { throw 'Could not dismiss the installer message' }
    }
    if (!(Test-Path -LiteralPath $foreignFile -PathType Leaf)) {
        throw "The installer removed a file from the foreign runtime folder (exit $code)"
    }
    Assert-SameFiles $foreignFiles @(Get-InstalledFiles $runtime)
    $expectedMessage = 'AQT could not verify the existing runtime folder. Installation stopped.'
    if ($code -ne 1 -or $observed.Message -cne $expectedMessage) {
        throw "Expected the installer to stop with exit 1 and '$expectedMessage', got exit $code and '$($observed.Message)'"
    }
    $null = Get-InstallRoot $baselineVersion
    if ((Test-Path -LiteralPath "${runtime}.installer-old") -or (Test-Path -LiteralPath "${runtime}.installer-old.owned")) {
        throw 'The installer left a retired runtime or marker for the foreign folder'
    }
    Remove-Item -LiteralPath $runtime -Recurse -Force
    Move-Item -LiteralPath $savedRuntime -Destination $runtime
    Write-Host 'PASS (i) Foreign runtime preserved'
}

$cli = Join-Path $runtime 'aqt.exe'
$writerExe = Join-Path $runtime 'aqtw.exe'
$env:Path = "$runtime;$env:Path"

& $cli setup --yes
if ($LASTEXITCODE -notin 0, 1) { throw "aqt setup exited $LASTEXITCODE" }
$task = Get-WriterTask
if ($task.Actions.Execute -ne $writerExe -or $task.Actions.Arguments -notmatch '\sserve\s*$' -or
    $task.Triggers.CimClass.CimClassName -notcontains 'MSFT_TaskLogonTrigger') {
    throw 'Setup did not register the installed aqtw.exe as a logon task'
}
$trail = & $cli trail status --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $trail.socket -notmatch '^\\\\\.\\pipe\\(aqt-trail-[0-9a-f]+)$') {
    throw 'Could not find the trail named pipe'
}
$pipeName = $Matches[1]
$writerPid = Wait-TaskWriter $pipeName $writerExe $baselineVersion
$launcherExe = Join-Path $runtime 'session-stand-in.exe'

if ($Trial -eq 'helper-failure') {
    # Keep a nested runtime file locked against removal while allowing the manifest to read it.
    $lockedPath = Join-Path $runtime "_internal\agent_quality_toolkit-$baselineVersion.dist-info\METADATA"
    $lock = [IO.File]::Open($lockedPath, 'Open', 'Read', 'Read')
    try {
        $beforeCancel = @(Get-InstalledFiles $root)
        $code = Invoke-WithConstrainedPowerShell { Invoke-Installer $Installer '/S /UPDATE' }
        if ($code -ne 1) { throw "Expected silent Cancel to exit 1, got $code" }
        Write-Host "aqt.exe present after cancelled update: $(Test-Path -LiteralPath $cli)"
        Assert-SameFiles $beforeCancel @(Get-InstalledFiles $root)
        $null = Get-InstallRoot $baselineVersion
        $reportedVersion = & $cli --version
        if ($LASTEXITCODE -ne 0 -or $reportedVersion -ne "agent-quality-toolkit $baselineVersion (commands aqt and aqt-toolkit)") {
            throw "Expected the old CLI to report $baselineVersion, got $reportedVersion"
        }
        Write-Host "Preserved CLI reports $reportedVersion"
        $null = Wait-TaskWriter $pipeName $writerExe $baselineVersion
        Write-Host 'PASS Helper failure with a persistent lock cancelled and preserved the old install and enabled writer'
    } finally {
        $lock.Dispose()
    }
    exit 0
}

if ($Trial -eq 'manual-reinstall') {
    # (h) The browser install's preselected reinstall choice calls the old uninstaller in place.
    $oldUninstaller = Join-Path $root 'uninstall.exe'
    if ((Invoke-Installer $oldUninstaller "/S _?=$root") -ne 0) { throw 'In-place v0.4.0 uninstall failed' }
    if ((Get-InstallEntry) -or (Test-Path -LiteralPath $cli) -or !(Test-Path -LiteralPath $runtime)) {
        throw 'Expected the old uninstaller to leave the locked runtime without aqt.exe'
    }
    if ((Wait-TaskWriter $pipeName $writerExe $baselineVersion) -ne $writerPid) {
        throw 'The original writer did not survive the in-place uninstall'
    }
    # Tauri removes an in-place uninstaller once that process returns.
    if (Test-Path -LiteralPath $oldUninstaller) { Remove-Item -LiteralPath $oldUninstaller -Force }
    if ((Invoke-Installer $Installer '/S') -ne 0) { throw 'Manual reinstall failed' }
    if ((Get-InstallRoot $version) -ne $root) { throw 'Manual reinstall changed the install directory' }
    Assert-SameFiles $freshFiles @(Get-InstalledFiles $root)
    $writerPid = Wait-TaskWriter $pipeName $writerExe $version $writerPid
    Write-Host 'PASS (h) Reinstalled over the locked runtime left by the old uninstaller'

    # Keep a deliberately disabled task disabled and clean up a retired runtime from a prior run.
    $writer = Get-Process -Id $writerPid
    try {
        Disable-ScheduledTask -InputObject (Get-WriterTask) | Out-Null
        Stop-ScheduledTask -InputObject (Get-WriterTask)
        if (!$writer.WaitForExit(10000)) { throw 'Could not stop the runner writer for the Retry trials' }
    } finally {
        $writer.Dispose()
    }
    $retiredRuntime = "${runtime}.installer-old"
    $null = New-Item -ItemType Directory -Path $retiredRuntime
    $null = New-Item -ItemType File -Path "$retiredRuntime.owned", "$retiredRuntime\retired.txt"

    # Verify the interactive Retry offered in passive mode as well as silent Cancel in the updater trial.
    $launcher = Start-SessionStandIn $launcherExe
    try {
        $code = Invoke-Installer $Installer '/P /UPDATE' -DuringRun {
            param($pending)
            $dialog = Wait-RetryDialog $pending
            if ($launcher.HasExited) { throw 'The session stand-in exited before Retry' }
            $launcher.Kill()
            $launcher.WaitForExit()
            if (![AqtUpdateSmoke]::ClickRetry($dialog)) { throw 'Could not click Retry' }
        }
        if ($code -ne 0) { throw 'Passive Retry did not complete the install' }
        Assert-SameFiles $freshFiles @(Get-InstalledFiles $root)
        if ((Get-WriterTask).Settings.Enabled) { throw 'The installer enabled a previously disabled writer task' }
        if ((Test-Path -LiteralPath $retiredRuntime) -or (Test-Path -LiteralPath "$retiredRuntime.owned")) {
            throw 'The installer left the retired runtime or its marker'
        }
        Write-Host 'PASS Passive Retry resumed installation, removed the retired runtime and left the writer task disabled'
    } finally {
        if (!$launcher.HasExited) { $launcher.Kill(); $launcher.WaitForExit() }
        $launcher.Dispose()
    }

    # Release the file at the Retry dialog to exercise recovery with the helper still unavailable.
    $lockedPath = Join-Path $runtime 'held-during-retry.txt'
    $lock = [IO.File]::Open($lockedPath, 'CreateNew', 'ReadWrite', 'None')
    try {
        $code = Invoke-WithConstrainedPowerShell {
            Invoke-Installer $Installer '/P /UPDATE' -DuringRun {
                param($pending)
                $dialog = Wait-RetryDialog $pending
                if (!(Test-Path -LiteralPath $cli)) { throw 'The installer removed aqt.exe before Retry' }
                $lock.Dispose()
                if (![AqtUpdateSmoke]::ClickRetry($dialog)) { throw 'Could not retry the runtime move' }
            }
        }
    } finally {
        $lock.Dispose()
    }
    if ($code -ne 0 -or (Get-WriterTask).Settings.Enabled) {
        throw 'Installation did not succeed with the writer helper unavailable'
    }
    Assert-SameFiles $freshFiles @(Get-InstalledFiles $root)
    Write-Host 'PASS Retry completed the update after the lock was released with the helper still unavailable'
    exit 0
}

# Save the old metadata first to recreate the prototype's mixed runtime separately.
$probeRuntime = Join-Path $work 'mixed-runtime'
$probeMetadata = New-Item -ItemType Directory -Force -Path (Join-Path $probeRuntime '_internal')
$oldMetadata = @(Get-ChildItem -LiteralPath (Join-Path $runtime '_internal') -Directory -Filter "*-$baselineVersion.dist-info")
if (!$oldMetadata.Count) { throw 'The published runtime has no v0.4.0 package metadata' }
foreach ($directory in $oldMetadata) {
    Copy-Item -LiteralPath $directory.FullName -Destination $probeMetadata.FullName -Recurse
}
$oldStart = Get-WriterStarts $cli | Where-Object { $_.data.version -eq $baselineVersion } | Select-Object -First 1
if (!$oldStart) { throw 'The old writer did not record its start' }

# (d) A running executable from the runtime stands in for a session launcher.
# Taking this path against v0.4.0 also detects an installer that copied any v0.5.0 files before aborting.
$launcher = Start-SessionStandIn $launcherExe
try {
    $beforeCancel = @(Get-InstalledFiles $root)
    if ($launcher.HasExited) { throw 'The session stand-in did not stay running' }

    # A task lookup error must still let Stop detect the running stand-in.
    $env:AQT_INSTALL_HELPER = Join-Path (Split-Path -Parent $PSScriptRoot) 'src-tauri/windows/writer-task.ps1'
    $env:AQT_INSTALL_RUNTIME = $runtime
    $powershell = Join-Path $env:WINDIR 'SysWOW64\WindowsPowerShell\v1.0\powershell.exe'
    $command = @'
$ErrorActionPreference = 'Stop'
function Get-ScheduledTask { throw 'Injected scheduled task lookup failure' }
& ([scriptblock]::Create([IO.File]::ReadAllText($env:AQT_INSTALL_HELPER))) Stop
exit $LASTEXITCODE
'@
    $output = (& $powershell -NoProfile -NonInteractive -Command $command 2>&1) -join "`n"
    $code = $LASTEXITCODE
    $standIn = "session-stand-in.exe ($($launcher.Id))"
    if ($code -ne 3 -or !$output.Contains($standIn) -or $output -notlike '*Injected scheduled task lookup failure*') {
        throw "Expected exit 3 and $standIn after lookup failed (exit $code): $output"
    }
    Write-Host "PASS Writer Stop returned exit 3 and named $standIn after lookup failed"

    if ((Invoke-Installer $Installer '/S /UPDATE /R /ARGS') -eq 0) { throw 'Silent update should have cancelled' }
    if ($launcher.HasExited) { throw 'The installer stopped the session stand-in' }
    Assert-SameFiles $beforeCancel @(Get-InstalledFiles $root)
    $null = Get-InstallRoot $baselineVersion
    $writerPid = Wait-TaskWriter $pipeName $writerExe $baselineVersion $writerPid
    Write-Host 'PASS (d) Silent update cancelled, kept the session alive and restored the old writer'
} finally {
    if (!$launcher.HasExited) { $launcher.Kill(); $launcher.WaitForExit() }
    $launcher.Dispose()
    Remove-Item -LiteralPath $launcherExe -Force
}

# (a) The Tauri updater's default passive mode, with restart and an empty /ARGS.
if ((Invoke-Installer $Installer '/P /UPDATE /R /ARGS') -ne 0) { throw 'Passive update failed' }
Write-Host 'PASS (a) Updater invocation finished on its own with exit 0'

# (b) Compare every installed relative path, including the uninstaller and package metadata.
if ((Get-InstallRoot $version) -ne $root) { throw 'Update changed the install directory' }
Assert-SameFiles $freshFiles @(Get-InstalledFiles $root)
Write-Host 'PASS (b) Updated files match the fresh install'

# (c) The task starts the new writer, which adds to the same signed trail.
$null = Wait-TaskWriter $pipeName $writerExe $version $writerPid
$versions = Get-PackageVersions $cli
Write-Host "Updated package versions $(ConvertTo-Json -InputObject $versions -Compress)"
if (@($versions.Values | Where-Object { $_ -ne $version }).Count) { throw 'Stale package versions after update' }
$starts = @(Get-WriterStarts $cli)
$newStart = $starts | Where-Object { $_.data.version -eq $version -and $_.chain.seq -gt $oldStart.chain.seq } |
    Select-Object -First 1
if ($oldStart.id -notin $starts.id -or !$newStart) { throw 'The trail does not contain both writer versions' }
& $cli trail verify
if ($LASTEXITCODE -ne 0) { throw "aqt trail verify exited $LASTEXITCODE" }
Write-Host 'PASS (c) The enabled task started the new writer and verify passed over both versions'
Write-Host 'PASS (f) Fresh install and writer-running update passed with machine policy Restricted'

# Recreate the prototype file layout and run the installed status implementation on that copy.
Copy-Item -Path "$runtime\*" -Destination $probeRuntime -Recurse -Force
$mixedVersions = Get-PackageVersions (Join-Path $probeRuntime 'aqt.exe')
Write-Host "Mixed package versions with $($oldMetadata.Count) old dist-info folders $(ConvertTo-Json -InputObject $mixedVersions -Compress)"
exit 0
