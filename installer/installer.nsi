; Installer of Tweakatoo, compiled by build_app.py (NSIS 3.11 or later: the older ones have known vulnerabilities).
; Always in Program Files: the program can be started as administrator, so nobody else must be able to change its files.
Unicode true
!if ${NSIS_PACKEDVERSION} < 0x0300B000
  !error "NSIS 3.11 or later is needed"
!endif
SetCompressor /SOLID lzma
!include MUI2.nsh
!include LogicLib.nsh
!include x64.nsh
!include WinVer.nsh

!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Tweakatoo"
!define RUN "Software\Microsoft\Windows\CurrentVersion\Run"

Name "Tweakatoo"
OutFile "${OUT}"
RequestExecutionLevel admin
ManifestDPIAware true
BrandingText "Tweakatoo ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1033 "ProductName" "Tweakatoo"
VIAddVersionKey /LANG=1033 "FileDescription" "Tweakatoo installer"
VIAddVersionKey /LANG=1033 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "MIT license"

!define MUI_ICON "${WORK}\tweakatoo.ico"
!define MUI_UNICON "${WORK}\tweakatoo.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${WORK}\side.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "${WORK}\side.bmp"
!define MUI_WELCOMEPAGE_TEXT "$(WELCOME)"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION Launch
; The second box of the last page, meant for a readme file
!define MUI_FINISHPAGE_SHOWREADME
!define MUI_FINISHPAGE_SHOWREADME_TEXT "$(DESKTOPLINK)"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION AddDesktopLink
!define MUI_UNCONFIRMPAGE_TEXT_TOP "$(UNTEXT)"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Italian"

LangString WELCOME ${LANG_ENGLISH} "A local dashboard for Windows: processes, system health, reversible optimization and cleanup.$\r$\n$\r$\nTweakatoo will be installed in $INSTDIR. Journal, settings and reports are kept in your user folder and survive updates.$\r$\n$\r$\nNothing in Windows is changed until you ask for it."
LangString WELCOME ${LANG_ITALIAN} "Una dashboard locale per Windows: processi, salute del sistema, ottimizzazione reversibile e pulizia.$\r$\n$\r$\nTweakatoo verrà installato in $INSTDIR. Diario, impostazioni e report restano nella tua cartella utente e sopravvivono agli aggiornamenti.$\r$\n$\r$\nNiente in Windows viene modificato finché non lo chiedi."
LangString UNTEXT ${LANG_ENGLISH} "Changes made to Windows with Tweakatoo stay as they are: to go back, undo them in its Journal before uninstalling. Journal, settings and reports are kept in %LOCALAPPDATA%\Tweakatoo."
LangString UNTEXT ${LANG_ITALIAN} "Le modifiche fatte a Windows con Tweakatoo restano: per tornare indietro, annullale dal suo Diario prima di disinstallare. Diario, impostazioni e report restano in %LOCALAPPDATA%\Tweakatoo."
LangString RUNNING ${LANG_ENGLISH} "Tweakatoo is running. Right-click its icon next to the clock, choose Exit, then try again."
LangString RUNNING ${LANG_ITALIAN} "Tweakatoo è in esecuzione. Clic destro sulla sua icona vicino all'orologio, scegli Esci, poi riprova."
LangString UNSUPPORTED ${LANG_ENGLISH} "Tweakatoo needs 64-bit Windows 10 or 11."
LangString UNSUPPORTED ${LANG_ITALIAN} "Tweakatoo richiede Windows 10 o 11 a 64 bit."
LangString DESKTOPLINK ${LANG_ENGLISH} "Add an icon to the desktop"
LangString DESKTOPLINK ${LANG_ITALIAN} "Aggiungi un'icona sul desktop"
LangString ADMINLINK ${LANG_ENGLISH} "Tweakatoo (administrator)"
LangString ADMINLINK ${LANG_ITALIAN} "Tweakatoo (amministratore)"

; Never closed by force: it could be halfway through a change to the system
!macro WAIT_CLOSED UN
Function ${UN}WaitClosed
  again:
  ${If} ${FileExists} "$INSTDIR\Tweakatoo.exe"
    ClearErrors
    FileOpen $0 "$INSTDIR\Tweakatoo.exe" a
    ${If} ${Errors}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(RUNNING)" /SD IDCANCEL IDRETRY again
      SetErrorLevel 3
      Quit
    ${EndIf}
    FileClose $0
  ${EndIf}
FunctionEnd
!macroend
!insertmacro WAIT_CLOSED ""
!insertmacro WAIT_CLOSED "un."

!macro COMMON
  SetRegView 64
  SetShellVarContext all
  StrCpy $INSTDIR "$PROGRAMFILES64\Tweakatoo" ; also cancels /D= and _?=: another folder might not be protected
!macroend

; Both languages: the installer can run again in another one
!macro REMOVE_LINKS
  Delete "$SMPROGRAMS\Tweakatoo.lnk"
  Delete "$SMPROGRAMS\Tweakatoo (administrator).lnk"
  Delete "$SMPROGRAMS\Tweakatoo (amministratore).lnk"
!macroend

Function .onInit
  !insertmacro COMMON
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "$(UNSUPPORTED)" /SD IDOK
    SetErrorLevel 2
    Quit
  ${EndIf}
FunctionEnd

Function un.onInit
  !insertmacro COMMON
FunctionEnd

; Through File Explorer: started from here it would have administrator rights
Function Launch
  Exec '"$WINDIR\explorer.exe" "$INSTDIR\Tweakatoo.exe"'
FunctionEnd

Function AddDesktopLink
  CreateShortcut "$DESKTOP\Tweakatoo.lnk" "$INSTDIR\Tweakatoo.exe"
FunctionEnd

Section
  Call WaitClosed
  RMDir /r "$INSTDIR\_internal"
  SetOutPath "$INSTDIR"
  ClearErrors
  File /r "${SOURCE}\*"
  ${If} ${Errors}
    SetErrorLevel 4
    Abort
  ${EndIf}
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  !insertmacro REMOVE_LINKS
  CreateShortcut "$SMPROGRAMS\Tweakatoo.lnk" "$INSTDIR\Tweakatoo.exe"
  CreateShortcut "$SMPROGRAMS\$(ADMINLINK).lnk" "$INSTDIR\Tweakatoo.exe"
  ; "Run as administrator" in the shortcut's properties: bit 0x20 of byte 21 of the .lnk file
  FileOpen $0 "$SMPROGRAMS\$(ADMINLINK).lnk" a
  FileSeek $0 21
  FileReadByte $0 $1
  IntOp $1 $1 | 0x20
  FileSeek $0 21
  FileWriteByte $0 $1
  FileClose $0

  WriteRegStr HKLM "${KEY}" "DisplayName" "Tweakatoo"
  WriteRegStr HKLM "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "${KEY}" "DisplayIcon" "$INSTDIR\Tweakatoo.exe"
  WriteRegStr HKLM "${KEY}" "Publisher" "Tweakatoo"
  WriteRegStr HKLM "${KEY}" "URLInfoAbout" "https://github.com/Kei333x/Tweakatoo"
  WriteRegStr HKLM "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKLM "${KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKLM "${KEY}" "EstimatedSize" ${SIZE_KB}
  WriteRegDWORD HKLM "${KEY}" "NoModify" 1
  WriteRegDWORD HKLM "${KEY}" "NoRepair" 1
SectionEnd

Section Uninstall
  Call un.WaitClosed
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\Tweakatoo.exe"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\THIRD-PARTY-NOTICES.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  !insertmacro REMOVE_LINKS
  Delete "$DESKTOP\Tweakatoo.lnk"
  DeleteRegKey HKLM "${KEY}"
  ; Automatic start, only if it starts this copy and not one run from its source
  ReadRegStr $0 HKCU "${RUN}" "MonitorProcessi"
  ${If} $0 == '"$INSTDIR\Tweakatoo.exe" --no-browser --tray'
    DeleteRegValue HKCU "${RUN}" "MonitorProcessi"
  ${EndIf}
SectionEnd
