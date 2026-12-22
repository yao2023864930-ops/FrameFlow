; FrameFlow is per-user. Its photo library is a sibling of Programs, never an install target.
Unicode True
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "Win\COM.nsh"
Name "FrameFlow ${VERSION}"
OutFile "${OUTPUT}"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 32
SetDatablockOptimize on
CRCCheck force
ManifestDPIAware true
BrandingText "FrameFlow   ${VERSION}"
ShowInstDetails nevershow
ShowUninstDetails nevershow
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "FrameFlow"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "FrameFlow Setup"
VIAddVersionKey "LegalCopyright" "FrameFlow"

!ifdef QA_ROOT
  !define APPDIR "${QA_ROOT}\Programs\FrameFlow"
  !define DESK "${QA_ROOT}\Desktop"
  !define START "${QA_ROOT}\Start"
  !define ARP "Software\FrameFlowInstallerTest-${QA_ID}"
!else
  !define APPDIR "$LOCALAPPDATA\Programs\FrameFlow"
  !define DESK "$DESKTOP"
  !define START "$SMPROGRAMS"
  !define ARP "Software\Microsoft\Windows\CurrentVersion\Uninstall\FrameFlow"
!endif
InstallDir "${APPDIR}"

!define MUI_ICON "${BRAND}\FrameFlow.ico"
!define MUI_UNICON "${BRAND}\FrameFlow.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${BRAND}\wizard.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "${BRAND}\wizard.bmp"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "欢迎安装 FrameFlow"
!define MUI_WELCOMEPAGE_TEXT "版本 ${VERSION}   ·   Windows 64 位$\r$\n$\r$\n在本机浏览 RAW、评星和导出照片。需要辅助选片时，可以单独启用千问。$\r$\n$\r$\n仅为当前用户安装。安装和升级不会清空已有评星与个人设置。$\r$\n$\r$\n如有正在使用的 FrameFlow 窗口，请先保存工作并退出。"
!insertmacro MUI_PAGE_WELCOME
!define MUI_COMPONENTSPAGE_TEXT_TOP "安装位置：$INSTDIR$\r$\n选择是否创建桌面快捷方式。"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\FrameFlow.exe"
!define MUI_FINISHPAGE_RUN_NOTCHECKED
!define MUI_FINISHPAGE_RUN_TEXT "打开 FrameFlow"
!define MUI_FINISHPAGE_TEXT "已安装 FrameFlow ${VERSION}。可以从开始菜单打开应用。$\r$\n$\r$\n首次使用请在左下角的「设置」中查看外观、评星和 AI 选项。"
!insertmacro MUI_PAGE_FINISH
!define MUI_UNCONFIRMPAGE_TEXT_TOP "将移除 FrameFlow 程序和本次安装创建的快捷方式。$\r$\n$\r$\n评星数据库、缓存、设置、凭据、照片与 Lightroom 副本均保留。"
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH
!insertmacro MUI_LANGUAGE "SimpChinese"

!macro GuardDirectory Path
  System::Call 'kernel32::GetFileAttributesW(w "${Path}") i.r8'
  ${If} $8 != -1
    IntOp $8 $8 & 0x400
    ${If} $8 != 0
      MessageBox MB_OK|MB_ICONSTOP "程序路径中存在目录链接，操作已停止。" /SD IDOK
      SetErrorLevel 3
      Abort
    ${EndIf}
  ${EndIf}
!macroend

!macro GuardRunning
  ${If} ${FileExists} "$INSTDIR\FrameFlow.exe"
    ; Windows may release the executable a moment after its last window exits.
    probeRetry:
    StrCpy $9 12
    probeOpen:
    ClearErrors
    FileOpen $0 "$INSTDIR\FrameFlow.exe" a
    ${If} ${Errors}
      IntOp $9 $9 - 1
      ${If} $9 > 0
        Sleep 250
        Goto probeOpen
      ${EndIf}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "程序文件正在使用或没有写入权限。请关闭 FrameFlow 后重试。" /SD IDCANCEL IDRETRY probeRetry
      SetErrorLevel 4
      Abort
    ${EndIf}
    FileClose $0
  ${EndIf}
!macroend

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "FrameFlow 需要 64 位 Windows。" /SD IDOK
    SetErrorLevel 1
    Abort
  ${EndIf}
  SetShellVarContext current
  StrCpy $INSTDIR "${APPDIR}"
  !include "${DIR_GUARDS}"
  ${If} ${FileExists} "$INSTDIR\*.*"
    ReadINIStr $0 "$INSTDIR\install.ini" "FrameFlow" "Owner"
    ${If} $0 != "FrameFlow.Desktop"
      MessageBox MB_OK|MB_ICONSTOP "该安装位置已有其他文件，已停止安装。$\r$\n$INSTDIR" /SD IDOK
      SetErrorLevel 2
      Abort
    ${EndIf}
  ${EndIf}
  !insertmacro GuardRunning
FunctionEnd

; On uninstall, only remove shortcuts that still point to this installation.
!macro ReadTarget Link
  StrCpy $3 ""
  !insertmacro ComHlpr_CreateInProcInstance ${CLSID_ShellLink} ${IID_IShellLink} r0 ""
  ${If} $0 P<> 0
    ${IUnknown::QueryInterface} $0 '("${IID_IPersistFile}",.r1)'
    ${If} $1 P<> 0
      ${IPersistFile::Load} $1 '("${Link}",0).r2'
      ${If} $2 = 0
        System::Call '$0->3(w .r3,i ${NSIS_MAX_STRLEN},p 0,i 0)i.r2'
      ${EndIf}
      ${IUnknown::Release} $1 ""
    ${EndIf}
    ${IUnknown::Release} $0 ""
  ${EndIf}
!macroend

!macro Shortcut Folder Id
  CreateDirectory "${Folder}"
  StrCpy $5 1
  ${If} ${FileExists} "${Folder}\FrameFlow.lnk"
    !insertmacro ReadTarget "${Folder}\FrameFlow.lnk"
    ${If} $3 != "$INSTDIR\FrameFlow.exe"
      System::Call 'kernel32::CopyFileW(w "${Folder}\FrameFlow.lnk",w "$INSTDIR\previous-${Id}.lnk",i 1)i.r5'
    ${EndIf}
  ${EndIf}
  ${If} $5 != 0
    SetOutPath "$INSTDIR"
    CreateShortCut "${Folder}\FrameFlow.lnk" "$INSTDIR\FrameFlow.exe" "" "$INSTDIR\FrameFlow.exe" 0 SW_SHOWNORMAL "" "FrameFlow ${VERSION}"
  ${EndIf}
!macroend

Section "FrameFlow 主程序和开始菜单快捷方式" SecCore
  SectionIn RO
  SetOutPath "$INSTDIR"
  WriteINIStr "$INSTDIR\install.ini" "FrameFlow" "Owner" "FrameFlow.Desktop"
  SetOverwrite on
  File /r "${PAYLOAD}\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  !insertmacro Shortcut "${START}" "start"
  WriteRegStr HKCU "${ARP}" "DisplayName" "FrameFlow"
  WriteRegStr HKCU "${ARP}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${ARP}" "DisplayIcon" "$INSTDIR\FrameFlow.exe,0"
  WriteRegStr HKCU "${ARP}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${ARP}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegStr HKCU "${ARP}" "QuietUninstallString" '$\"$INSTDIR\Uninstall.exe$\" /S'
  WriteRegDWORD HKCU "${ARP}" "EstimatedSize" ${SIZE_KB}
  WriteRegDWORD HKCU "${ARP}" "NoModify" 1
  WriteRegDWORD HKCU "${ARP}" "NoRepair" 1
SectionEnd

Section "创建桌面快捷方式" SecDesktop
  !insertmacro Shortcut "${DESK}" "desktop"
SectionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecCore} "安装 FrameFlow、RAW 解码组件与 ExifTool。无需另行安装 Python。"
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "在桌面打开 FrameFlow。若已有同名快捷方式，先备份，卸载后恢复。"
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Function un.onInit
  SetShellVarContext current
  ReadINIStr $0 "$INSTDIR\install.ini" "FrameFlow" "Owner"
  ${If} $INSTDIR != "${APPDIR}"
  ${OrIf} $0 != "FrameFlow.Desktop"
    MessageBox MB_OK|MB_ICONSTOP "无法确认这是 FrameFlow 的安装目录，未执行卸载。" /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  !include "${DIR_GUARDS}"
  !insertmacro GuardRunning
FunctionEnd

!macro RemoveShortcut Folder Id
  ${If} ${FileExists} "${Folder}\FrameFlow.lnk"
    !insertmacro ReadTarget "${Folder}\FrameFlow.lnk"
    ${If} $3 == "$INSTDIR\FrameFlow.exe"
      Delete "${Folder}\FrameFlow.lnk"
      ${If} ${FileExists} "$INSTDIR\previous-${Id}.lnk"
        System::Call 'kernel32::CopyFileW(w "$INSTDIR\previous-${Id}.lnk",w "${Folder}\FrameFlow.lnk",i 1)i.r5'
        ${If} $5 != 0
          Delete "$INSTDIR\previous-${Id}.lnk"
        ${EndIf}
      ${EndIf}
    ${EndIf}
  ${EndIf}
!macroend

Section "Uninstall"
  !insertmacro RemoveShortcut "${DESK}" "desktop"
  !insertmacro RemoveShortcut "${START}" "start"
  !include "${REMOVE_FILES}"
  ReadRegStr $0 HKCU "${ARP}" "InstallLocation"
  ${If} $0 == "$INSTDIR"
    DeleteRegKey HKCU "${ARP}"
  ${EndIf}
  Delete "$INSTDIR\install.ini"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
