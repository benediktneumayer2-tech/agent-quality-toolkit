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
!define AQT_WRITER_HELPER "$PLUGINSDIR\aqt-writer-task.ps1"
!define AQT_WRITER_RESUME "${AQT_WRITER_HELPER}.resume"
!define AQT_RUNTIME_PARENT "$INSTDIR\runtime"
!define AQT_RUNTIME_DIR "${AQT_RUNTIME_PARENT}\aqt"
!define AQT_RETIRED_RUNTIME "${AQT_RUNTIME_DIR}.installer-old"
!define AQT_RETIRED_MARKER "${AQT_RETIRED_RUNTIME}.owned"
Var AqtRuntimeAction
Var AqtRuntimeExit
Var AqtRuntimeOutput
Var AqtMoveAttempts
Var AqtMarkerHandle

Function AqtWriterTask
  InitPluginsDir
  ${If} $AqtRuntimeAction == "Start"
  ${AndIf} ${FileExists} "${AQT_WRITER_RESUME}"
    ; Stop recorded that the AQT task was enabled. Restore it even if PowerShell now fails.
    nsExec::ExecToLog /TIMEOUT=15000 `"$SYSDIR\schtasks.exe" /Change /TN "\aqt-trail" /Enable`
    Pop $AqtRuntimeExit
    ${If} $AqtRuntimeExit == "0"
      nsExec::ExecToLog /TIMEOUT=15000 `"$SYSDIR\schtasks.exe" /Run /TN "\aqt-trail"`
      Pop $AqtRuntimeExit
    ${EndIf}
    ${If} $AqtRuntimeExit != "0"
      DetailPrint "Could not restart aqt-trail: $AqtRuntimeExit"
    ${EndIf}
    Return
  ${EndIf}

  IfFileExists "${AQT_WRITER_HELPER}" aqt_helper_ready
  File /oname=${AQT_WRITER_HELPER} "${AQT_WRITER_SCRIPT}"
  aqt_helper_ready:
  ; Run the helper as a command under execution policy and keep paths out of the command text.
  System::Call 'kernel32::SetEnvironmentVariableW(w "AQT_INSTALL_RUNTIME", w "${AQT_RUNTIME_DIR}") i .s'
  Pop $AqtRuntimeExit
  System::Call 'kernel32::SetEnvironmentVariableW(w "AQT_INSTALL_HELPER", w "${AQT_WRITER_HELPER}") i .s'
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

Function AqtCleanRetiredRuntime
  ; Keep the marker outside the retired directory so it survives a partial cleanup.
  IfFileExists "${AQT_RETIRED_MARKER}" 0 aqt_cleanup_done
  RMDir /r "${AQT_RETIRED_RUNTIME}"
  IfFileExists "${AQT_RETIRED_RUNTIME}" aqt_cleanup_done
  Delete "${AQT_RETIRED_MARKER}"
  aqt_cleanup_done:
FunctionEnd

!macro AQT_CHECK_RUNTIME_DIR DIR ON_MISSING
  System::Call 'kernel32::GetFileAttributesW(w "${DIR}") i .s ?e'
  Pop $AqtRuntimeOutput
  Pop $AqtRuntimeExit
  ${If} $AqtRuntimeExit = -1
    ${If} $AqtRuntimeOutput = 2 ; ERROR_FILE_NOT_FOUND
    ${OrIf} $AqtRuntimeOutput = 3 ; ERROR_PATH_NOT_FOUND
      Goto ${ON_MISSING}
    ${EndIf}
    Goto aqt_unverified_runtime
  ${EndIf}
  ; Require FILE_ATTRIBUTE_DIRECTORY and reject FILE_ATTRIBUTE_REPARSE_POINT.
  IntOp $AqtRuntimeExit $AqtRuntimeExit & 0x410
  IntCmp $AqtRuntimeExit 0x10 0 aqt_unverified_runtime aqt_unverified_runtime
!macroend

!macro NSIS_HOOK_PREINSTALL
  aqt_wait_runtime:
  !insertmacro AQT_CHECK_RUNTIME_DIR "${AQT_RUNTIME_PARENT}" aqt_runtime_ready
  !insertmacro AQT_CHECK_RUNTIME_DIR "${AQT_RUNTIME_DIR}" aqt_runtime_ready
  !insertmacro AQT_CHECK_RUNTIME_DIR "${AQT_RUNTIME_DIR}\_internal" aqt_unverified_runtime

  ; Tauri remembers the install location even after an in-place uninstall.
  ReadRegStr $AqtRuntimeOutput SHCTX "${MANUPRODUCTKEY}" ""
  StrCmp $AqtRuntimeOutput "$INSTDIR" 0 aqt_unverified_runtime
  IfFileExists "${AQT_RUNTIME_DIR}\aqt.exe" 0 aqt_check_legacy_runtime
  IfFileExists "${AQT_RUNTIME_DIR}\_internal\aqt_evidence\_data\catalogues.json" aqt_runtime_owned aqt_unverified_runtime

  aqt_check_legacy_runtime:
  ; An in-place uninstall can leave the locked writer and its DLLs. Its task still names the writer.
  IfFileExists "${AQT_RUNTIME_DIR}\aqtw.exe" 0 aqt_unverified_runtime
  System::Call 'kernel32::SetEnvironmentVariableW(w "AQT_INSTALL_RUNTIME", w "${AQT_RUNTIME_DIR}") i .s'
  Pop $AqtRuntimeExit
  StrCmp $AqtRuntimeExit "0" aqt_unverified_runtime
  nsExec::Exec /TIMEOUT=15000 `"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "$$task = Get-ScheduledTask -TaskPath '\' -TaskName 'aqt-trail' -ErrorAction Stop; if (@($$task.Actions).Count -eq 1 -and $$task.Actions.Execute -ieq (Join-Path $$env:AQT_INSTALL_RUNTIME 'aqtw.exe') -and $$task.Actions.Arguments -match '^-m\s+aqt_trail\.cli\s+.+\sserve\s*$$') { exit 0 }; exit 1"`
  Pop $AqtRuntimeExit
  StrCmp $AqtRuntimeExit "0" aqt_runtime_owned

  aqt_unverified_runtime:
  StrCpy $AqtRuntimeOutput "AQT could not verify the existing runtime folder. Installation stopped."
  DetailPrint "$AqtRuntimeOutput"
  ${If} ${Silent}
    ; A silent caller can capture the same refusal on its redirected stderr.
    System::Call 'kernel32::GetStdHandle(i -12) p .s'
    Pop $AqtRuntimeExit
    ${If} $AqtRuntimeExit != "0"
    ${AndIf} $AqtRuntimeExit != "-1"
      FileWrite $AqtRuntimeExit "$AqtRuntimeOutput$\r$\n"
    ${EndIf}
  ${EndIf}
  MessageBox MB_OK|MB_ICONSTOP "$AqtRuntimeOutput" /SD IDOK
  Goto aqt_restore_task

  aqt_runtime_owned:
  StrCpy $AqtRuntimeAction "Stop"
  Call AqtWriterTask
  ${If} $AqtRuntimeExit == "3"
    StrCpy $AqtRuntimeOutput "AQT or an agent session is still running.$\r$\n$AqtRuntimeOutput"
    Goto aqt_retry_runtime
  ${EndIf}

  ; Move the entire runtime before copying. A failed rename leaves it intact.
  Call AqtCleanRetiredRuntime
  StrCpy $AqtRuntimeOutput "AQT could not move its runtime."
  IfFileExists "${AQT_RETIRED_RUNTIME}" aqt_retry_runtime
  ClearErrors
  FileOpen $AqtMarkerHandle "${AQT_RETIRED_MARKER}" a
  IfErrors aqt_retry_runtime
  FileClose $AqtMarkerHandle

  StrCpy $AqtMoveAttempts 6
  aqt_move_runtime:
  ClearErrors
  Rename "${AQT_RUNTIME_DIR}" "${AQT_RETIRED_RUNTIME}"
  IfErrors 0 aqt_runtime_ready
  IntOp $AqtMoveAttempts $AqtMoveAttempts - 1
  ${If} $AqtMoveAttempts > 0
    Sleep 1000
    Goto aqt_move_runtime
  ${EndIf}
  Delete "${AQT_RETIRED_MARKER}"

  aqt_retry_runtime:
  MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$AqtRuntimeOutput$\r$\n$\r$\nClose AQT or its agent session, or end aqt-trail in Task Scheduler. Then choose Retry. Cancel keeps the installed version." /SD IDCANCEL IDRETRY aqt_wait_runtime
  aqt_restore_task:
  IfFileExists "${AQT_WRITER_RESUME}" 0 aqt_cancel_install
  StrCpy $AqtRuntimeAction "Start"
  Call AqtWriterTask
  aqt_cancel_install:
  SetErrorLevel 1
  Quit
  aqt_runtime_ready:
  ClearErrors
!macroend

!macro NSIS_HOOK_POSTINSTALL
  !insertmacro AQT_USER_PATH add
  Call AqtCleanRetiredRuntime
  ; A writer restart failure cannot undo the install. The helper logs it.
  StrCpy $AqtRuntimeAction "Start"
  Call AqtWriterTask
  ClearErrors
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  !insertmacro AQT_USER_PATH remove
!macroend
