# StudySync 安装包签名（自签名证书，仅本机信任链生效）
#
# 首次准备（2026-11-13 已做过，证书有效期 5 年）：
#   1) New-SelfSignedCertificate -Type CodeSigningCert -Subject 'CN=StudySync AI (drq1223)'
#      -CertStoreLocation Cert:\CurrentUser\My -NotAfter (Get-Date).AddYears(5)
#   2) 导出公钥并导入 Cert:\CurrentUser\Root 与 TrustedPublisher
#      （用户已知情同意：仅信任这一张自签证书，拷贝到别人电脑无效）
#
# 用法：每次 makensis 出包后跑一次
#   powershell -NoProfile -File sign_installer.ps1            # 签最新的 Setup exe
#   powershell -NoProfile -File sign_installer.ps1 -Path xx   # 签指定文件
param([string]$Path = "")

if (-not $Path) {
    $latest = Get-ChildItem "$PSScriptRoot\..\..\packaging\dist\StudySync-Setup-*.exe" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $latest) { Write-Error "packaging/dist 下没有 Setup exe"; exit 1 }
    $Path = $latest.FullName
}

$cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert -ErrorAction SilentlyContinue |
    Where-Object Subject -like "*StudySync*" | Select-Object -First 1
if (-not $cert) {
    Write-Error "没找到 StudySync 签名证书（证书可能被删或过期，重建步骤见本文件头部注释）"
    exit 1
}

$r = Set-AuthenticodeSignature -FilePath $Path -Certificate $cert
Write-Output ("sign: {0} -> {1} ({2})" -f $Path, $r.Status, $cert.Subject)
if ($r.Status -ne "Valid") { exit 1 }
