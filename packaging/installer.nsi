; Per-user installer: no administrator rights needed.
; makensis -DSRC=<app folder> -DVERSION=1.0.0 -DOUT=<setup.exe> packaging/installer.nsi
Unicode true
SetCompressor /SOLID lzma
SetCompressorDictSize 64
!include MUI2.nsh
!include FileFunc.nsh
Name "URVideoPlayer"
OutFile "${OUT}"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\URVideoPlayer"
!define UN "Software\Microsoft\Windows\CurrentVersion\Uninstall\URVideoPlayer"
VIProductVersion "${VERSION}.0"
VIAddVersionKey ProductName "URVideoPlayer"
VIAddVersionKey FileDescription "URVideoPlayer Setup"
VIAddVersionKey FileVersion "${VERSION}"
VIAddVersionKey LegalCopyright "GPL-3.0-or-later"
!define MUI_ICON "${__FILEDIR__}/../app/urvideoplayer.ico"
!define MUI_UNICON "${__FILEDIR__}/../app/urvideoplayer.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\URVideoPlayer.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Open URVideoPlayer"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE English

Section
  ; A running copy locks these files. Stop early instead of installing half of it.
  IfFileExists "$INSTDIR\runtime\pythonw.exe" 0 fresh
  ClearErrors
  FileOpen $0 "$INSTDIR\runtime\pythonw.exe" a
  IfErrors 0 +3
    MessageBox MB_OK|MB_ICONEXCLAMATION "Close URVideoPlayer, then run this installer again." /SD IDOK
    Abort
  FileClose $0
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\engine"
  RMDir /r "$INSTDIR\runtime"
fresh:
  SetOutPath "$INSTDIR"
  File /r "${SRC}\*"
  CreateShortcut "$SMPROGRAMS\URVideoPlayer.lnk" "$INSTDIR\URVideoPlayer.exe"
  CreateShortcut "$DESKTOP\URVideoPlayer.lnk" "$INSTDIR\URVideoPlayer.exe"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${UN}" DisplayName "URVideoPlayer"
  WriteRegStr HKCU "${UN}" DisplayVersion "${VERSION}"
  WriteRegStr HKCU "${UN}" DisplayIcon "$INSTDIR\URVideoPlayer.exe"
  WriteRegStr HKCU "${UN}" Publisher "sahilmaddi"
  WriteRegStr HKCU "${UN}" URLInfoAbout "https://github.com/sahilmaddi/urvideoplayer"
  WriteRegStr HKCU "${UN}" UninstallString '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UN}" QuietUninstallString '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UN}" NoModify 1
  WriteRegDWORD HKCU "${UN}" NoRepair 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UN}" EstimatedSize "$0"
SectionEnd

; Settings and watch history in %LOCALAPPDATA%\URVideoPlayer, and all videos, are left alone.
Section Uninstall
  Delete "$DESKTOP\URVideoPlayer.lnk"
  Delete "$SMPROGRAMS\URVideoPlayer.lnk"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\engine"
  RMDir /r "$INSTDIR\runtime"
  Delete "$INSTDIR\URVideoPlayer.exe"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\THIRD-PARTY.md"
  Delete "$INSTDIR\BUILD.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UN}"
  DeleteRegKey HKCU "Software\Classes\URVideoPlayer.Media"
  DeleteRegKey HKCU "Software\Classes\Applications\URVideoPlayer.exe"
SectionEnd
