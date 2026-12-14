; Hooks of the Windows installer (Tauri's NSIS installer, per-user, see tauri.windows.conf.json).
; They put the folder of the bundled aqt.exe ($INSTDIR\runtime\aqt) on the user's PATH and take it off again
; when the app is uninstalled. The folder holds only aqt.exe, aqt-toolkit.exe, aqtw.exe and _internal\, so no DLL of the
; runtime is found through PATH. PowerShell edits HKCU\Environment\Path and keeps it REG_EXPAND_SZ, so entries
; such as %USERPROFILE%\bin stay as they were; then the running programs are told the environment changed
; (new terminals see the entry; open ones keep their old PATH).

!macro AQT_USER_PATH ACTION
  nsExec::ExecToLog `powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "$$d='$INSTDIR\runtime\aqt'; $$k=[Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Environment'); $$p=@([string]$$k.GetValue('Path','','DoNotExpandEnvironmentNames') -split ';' | ? { $$_ -and $$_.TrimEnd('\') -ne $$d }); if ('${ACTION}' -eq 'add') { $$p += $$d }; if ($$p) { $$k.SetValue('Path', ($$p -join ';'), 'ExpandString') } else { $$k.DeleteValue('Path', $$false) }"`
  Pop $R9
  SendMessage 0xFFFF 0x1A 0 "STR:Environment" /TIMEOUT=5000
!macroend

!define AQT_WRITER_SCRIPT "${__FILEDIR__}\writer-task.ps1"
!define AQT_RUNTIME_DIR "$INSTDIR\runtime\aqt"
Var AqtRuntimeAction
Var AqtRuntimeExit
Var AqtRuntimeOutput
Var AqtRemovalAttempts

Function AqtWriterTask
  InitPluginsDir
  IfFileExists "$PLUGINSDIR\aqt-writer-task.ps1" aqt_helper_ready
  File /oname=$PLUGINSDIR\aqt-writer-task.ps1 "${AQT_WRITER_SCRIPT}"
  aqt_helper_ready:
  ; Run the helper as a command under execution policy and keep paths out of the command text.
  System::Call 'kernel32::SetEnvironmentVariableW(w "AQT_INSTALL_RUNTIME", w "${AQT_RUNTIME_DIR}") i .s'
  Pop $AqtRuntimeExit
  System::Call 'kernel32::SetEnvironmentVariableW(w "AQT_INSTALL_HELPER", w "$PLUGINSDIR\aqt-writer-task.ps1") i .s'
  Pop $AqtRuntimeOutput
  ${If} $AqtRuntimeExit == "0"
  ${OrIf} $AqtRuntimeOutput == "0"
    StrCpy $AqtRuntimeExit "error"
    StrCpy $AqtRuntimeOutput "Could not set the helper environment"
  ${Else}
    nsExec::ExecToStack /TIMEOUT=90000 `"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "$$ErrorActionPreference = 'Stop'; & ([scriptblock]::Create([IO.File]::ReadAllText($$env:AQT_INSTALL_HELPER))) $AqtRuntimeAction; exit $$LASTEXITCODE"`
    Pop $AqtRuntimeExit
    Pop $AqtRuntimeOutput
  ${EndIf}

  ${If} $AqtRuntimeExit != "0"
    DetailPrint "AQT writer task ($AqtRuntimeAction): $AqtRuntimeExit $AqtRuntimeOutput"
  ${EndIf}
FunctionEnd

!macro NSIS_HOOK_PREINSTALL
  ; Uninstalling in place can leave the locked runtime without aqt.exe.
  IfFileExists "${AQT_RUNTIME_DIR}\*.*" 0 aqt_runtime_ready
  aqt_wait_runtime:
  StrCpy $AqtRuntimeAction "Stop"
  Call AqtWriterTask
  ${If} $AqtRuntimeExit == "3"
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "AQT or an agent session started by AQT is still running.$\r$\n$\r$\n$AqtRuntimeOutput$\r$\n$\r$\nClose it or end the task aqt-trail in Task Scheduler, then choose Retry. Cancel keeps the installed version." /SD IDCANCEL IDRETRY aqt_wait_runtime
    StrCpy $AqtRuntimeAction "Start"
    Call AqtWriterTask
    SetErrorLevel 1
    Quit
  ${EndIf}

  ; Successful removal gates the copy even if the PowerShell helper could not run.
  StrCpy $AqtRemovalAttempts 6
  aqt_remove_runtime:
  RMDir /r "${AQT_RUNTIME_DIR}"
  IfFileExists "${AQT_RUNTIME_DIR}" 0 aqt_runtime_ready
  IntOp $AqtRemovalAttempts $AqtRemovalAttempts - 1
  ${If} $AqtRemovalAttempts > 0
    Sleep 1000
    Goto aqt_remove_runtime
  ${EndIf}
  MessageBox MB_OK|MB_ICONSTOP "AQT could not remove its old runtime. It may be partly removed. End the task aqt-trail in Task Scheduler or close the agent session AQT started, then run this installer again." /SD IDOK
  SetErrorLevel 1
  Quit
  aqt_runtime_ready:
  ClearErrors
!macroend

!macro NSIS_HOOK_POSTINSTALL
  !insertmacro AQT_USER_PATH add
  ; A writer restart failure cannot undo the install. The helper logs it.
  StrCpy $AqtRuntimeAction "Start"
  Call AqtWriterTask
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  !insertmacro AQT_USER_PATH remove
!macroend
