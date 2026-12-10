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

!macro AQT_WRITER_TASK ACTION
  Push $R8
  Push $R9
  InitPluginsDir
  File /oname=$PLUGINSDIR\aqt-writer-task.ps1 "${AQT_WRITER_SCRIPT}"
  nsExec::ExecToStack /TIMEOUT=18000 '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\aqt-writer-task.ps1" -Action ${ACTION} -InstallDir "$INSTDIR"'
  Pop $R9
  Pop $R8
  ${If} $R9 != "0"
    DetailPrint "AQT writer task (${ACTION}): $R9 $R8"
    MessageBox MB_OK|MB_ICONSTOP "AQT could not complete the writer task step (${ACTION}). $R8" /SD IDOK
    SetErrorLevel 1
    Quit
  ${EndIf}
  Pop $R9
  Pop $R8
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro AQT_WRITER_TASK Stop
!macroend

!macro NSIS_HOOK_POSTINSTALL
  !insertmacro AQT_USER_PATH add
  !insertmacro AQT_WRITER_TASK Start
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro AQT_WRITER_TASK Remove
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  !insertmacro AQT_USER_PATH remove
!macroend
