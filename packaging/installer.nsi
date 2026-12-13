; StudySync AI 安装包脚本（NSIS 3.x）
; 构建: makensis installer.nsi   （在 packaging/ 目录，需先 PyInstaller 出 backend/dist/StudySync）
; 输出: dist/StudySync-Setup-1.5.9.exe

Unicode true
SetCompressor /SOLID lzma

!define PRODUCT   "StudySync AI"
!define VERSION   "1.5.9"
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
; 安装完成页：默认勾选「启动 StudySync AI」，点完成即自动打开
!define MUI_FINISHPAGE_RUN           "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT      "启动 StudySync AI"
!insertmacro MUI_PAGE_FINISH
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
  ; 路径含空格必须带引号：否则「应用和功能」点卸载会执行成 C:\Program 而失败
  WriteRegStr HKLM "${UNINSTKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKLM "${UNINSTKEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegStr HKLM "${UNINSTKEY}" "Publisher"       "drq1223"
  WriteRegDword HKLM "${UNINSTKEY}" "NoModify" 1
  WriteRegDword HKLM "${UNINSTKEY}" "NoRepair" 1

  CreateDirectory "$SMPROGRAMS\${PRODUCT}"
  CreateShortCut  "$SMPROGRAMS\${PRODUCT}\${PRODUCT}.lnk" "$INSTDIR\${EXE}"
  CreateShortCut  "$SMPROGRAMS\${PRODUCT}\卸载 ${PRODUCT}.lnk" "$INSTDIR\Uninstall.exe"

  ; 手机互联（V1.2.4）：入站规则只放行「专用网络」的 8710 端口。
  ; 服务默认仍绑 127.0.0.1——不开设置页开关，这条规则形同虚设（无监听）。
  nsExec::Exec 'netsh advfirewall firewall delete rule name="StudySync AI Mobile"'
  nsExec::Exec 'netsh advfirewall firewall add rule name="StudySync AI Mobile" dir=in action=allow protocol=TCP localport=8710 profile=private'
SectionEnd

Section "桌面快捷方式" SecDesktop
  CreateShortCut "$DESKTOP\${PRODUCT}.lnk" "$INSTDIR\${EXE}"
SectionEnd

; 自启键与程序内设置页（app/cli.py cmd_autostart）统一用 HKCU。
; 注意：安装器以 admin 提权运行，若「标准用户登录 + 输入另一管理员密码」安装，
; 这里的 HKCU 会落到那个管理员账户而非当前用户；此时到设置页手动开一次即可。
; 不改成 HKLM 的原因：程序普通运行无 HKLM 写权限，会与设置页开关打架。
Section /o "开机自动启动" SecAutostart
  WriteRegStr HKCU "${RUNKEY}" "StudySyncAI" '"$INSTDIR\${EXE}"'
SectionEnd

; ---- 版本信息（exe 属性页）----
VIProductVersion 1.5.9.0
VIAddVersionKey /LANG=2052 "ProductName" "${PRODUCT}"
VIAddVersionKey /LANG=2052 "FileDescription" "学习通 → Microsoft To Do 自动同步"
VIAddVersionKey /LANG=2052 "ProductVersion" "${VERSION}.0"
VIAddVersionKey /LANG=2052 "FileVersion" "${VERSION}.0"
VIAddVersionKey /LANG=2052 "LegalCopyright" "drq1223 · 仅供个人学习使用"

; ---- 卸载 ----
Section "Uninstall"
  ; 提醒计划任务 + Run 键清理由程序自己干（schtasks 枚举逻辑在 Python 里，可靠）。
  ; 加超时：schtasks /Query 全量枚举在任务多的机器上会拖住整个卸载界面。
  nsExec::ExecToStack /TIMEOUT=20000 '"$INSTDIR\${EXE}" --cleanup-tasks'
  Pop $0
  Pop $1
  ; 两个 hive 都清：程序内设置页写 HKCU，旧版/提权安装可能落在 HKLM
  DeleteRegValue HKCU "${RUNKEY}" "StudySyncAI"
  DeleteRegValue HKLM "${RUNKEY}" "StudySyncAI"

  nsExec::Exec 'taskkill /IM "${EXE}" /F'
  Sleep 500

  ; 手机互联的防火墙入站规则一并撤掉
  nsExec::Exec 'netsh advfirewall firewall delete rule name="StudySync AI Mobile"'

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
