; StudySync AI 安装包脚本（NSIS 3.x）
; 构建: makensis installer.nsi   （在 packaging/ 目录，需先 PyInstaller 出 backend/dist/StudySync）
; 输出: dist/StudySync-Setup-1.2.1.exe

Unicode true
SetCompressor /SOLID lzma

!define PRODUCT   "StudySync AI"
!define VERSION   "1.2.1"
!define EXE       "StudySync.exe"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\StudySyncAI"
!define RUNKEY    "Software\Microsoft\Windows\CurrentVersion\Run"

Name "${PRODUCT} ${VERSION}"
OutFile "dist\StudySync-Setup-${VERSION}.exe"
InstallDir "$PROGRAMFILES64\StudySync"
InstallDirRegKey HKLM "${UNINSTKEY}" "InstallLocation"
RequestExecutionLevel admin

; ---- 现代界面 ----
!include MUI2.nsh
!define MUI_ICON   "icons\icon.ico"
!define MUI_UNICON "icons\icon.ico"
!define MUI_ABORTWARNING

!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

; ---- 组件 ----
Section "StudySync AI（必需）" SecCore
  SectionIn RO
  ; 服务在跑则先停（文件占用）
  nsExec::Exec 'taskkill /IM "${EXE}" /F'
  Sleep 500

  SetOutPath "$INSTDIR"
  File /r "..\backend\dist\StudySync\*.*"

  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKLM "${UNINSTKEY}" "DisplayName"     "${PRODUCT}"
  WriteRegStr HKLM "${UNINSTKEY}" "DisplayVersion"  "${VERSION}"
  WriteRegStr HKLM "${UNINSTKEY}" "DisplayIcon"     "$INSTDIR\${EXE}"
  WriteRegStr HKLM "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNINSTKEY}" "UninstallString" "$INSTDIR\Uninstall.exe"
  WriteRegStr HKLM "${UNINSTKEY}" "Publisher"       "drq1223"

  CreateDirectory "$SMPROGRAMS\${PRODUCT}"
  CreateShortCut  "$SMPROGRAMS\${PRODUCT}\${PRODUCT}.lnk" "$INSTDIR\${EXE}"
  CreateShortCut  "$SMPROGRAMS\${PRODUCT}\卸载 ${PRODUCT}.lnk" "$INSTDIR\Uninstall.exe"
SectionEnd

Section "桌面快捷方式" SecDesktop
  CreateShortCut "$DESKTOP\${PRODUCT}.lnk" "$INSTDIR\${EXE}"
SectionEnd

Section /o "开机自动启动" SecAutostart
  WriteRegStr HKCU "${RUNKEY}" "StudySyncAI" '"$INSTDIR\${EXE}"'
SectionEnd

; ---- 版本信息（exe 属性页）----
VIProductVersion 1.2.1.0
VIAddVersionKey /LANG=2052 "ProductName" "${PRODUCT}"
VIAddVersionKey /LANG=2052 "FileDescription" "学习通 → Microsoft To Do 自动同步"
VIAddVersionKey /LANG=2052 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=2052 "LegalCopyright" "drq1223 · 仅供个人学习使用"

; ---- 卸载 ----
Section "Uninstall"
  ; 提醒计划任务 + Run 键清理由程序自己干（schtasks 枚举逻辑在 Python 里，可靠）
  ExecWait '"$INSTDIR\${EXE}" --cleanup-tasks'
  DeleteRegValue HKCU "${RUNKEY}" "StudySyncAI"

  nsExec::Exec 'taskkill /IM "${EXE}" /F'
  Sleep 500

  Delete "$DESKTOP\${PRODUCT}.lnk"
  RMDir /r "$SMPROGRAMS\${PRODUCT}"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKLM "${UNINSTKEY}"

  ; 数据目录（任务库/知识库/设置）单独问一次；静默卸载（/S）默认保留数据。
  ; 用显式 label——相对跳转（+1/+2）数错一行就是「选否反而删数据」的事故
  MessageBox MB_YESNO|MB_ICONQUESTION \
    "是否同时删除你的全部数据（任务、知识库、设置）？$\n$\n\
     选「否」将保留：$APPDATA\StudySync$\n\
     （学习通/微软的登录凭据保存在 Windows 凭据管理器，不受此影响）" \
    /SD IDNO IDYES del_data IDNO keep_data
del_data:
  RMDir /r "$APPDATA\StudySync"
keep_data:
SectionEnd
