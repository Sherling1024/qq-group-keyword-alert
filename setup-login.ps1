# 设置 QQ 自动登录（密码回退）
# 作用：把 QQ 号和密码的 MD5 写入 login.env，NapCat 在“快速登录”失效时用它自动登录。
# 运行方式：双击 设置QQ登录.bat
# 注意：密码不会离开本机；但 MD5 等同登录凭据，login.env 不要发给任何人。

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$envFile = Join-Path $root 'login.env'

Write-Host ''
Write-Host '===== QQ 自动登录设置 =====' -ForegroundColor Cyan
Write-Host '说明：当 QQ 的快速登录凭证过期时，NapCat 会用这里的账号+密码自动登录。'
Write-Host ''

$defaultAccount = ''
if ([string]::IsNullOrWhiteSpace($defaultAccount)) {
    $account = Read-Host "QQ 号"
} else {
    $account = Read-Host ("QQ 号（直接回车使用 {0}）" -f $defaultAccount)
    if ([string]::IsNullOrWhiteSpace($account)) { $account = $defaultAccount }
}
$account = $account.Trim()
if ($account -notmatch '^\d{5,12}$') {
    Write-Host 'QQ 号格式不对，已取消。' -ForegroundColor Red
    exit 1
}

$secure = Read-Host 'QQ 密码（输入时不显示，回车确认）' -AsSecureString
if ($null -eq $secure) {
    Write-Host '已取消。' -ForegroundColor Yellow
    exit 1
}

$bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $plain = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
} finally {
    [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}

if ([string]::IsNullOrEmpty($plain)) {
    Write-Host '密码为空，已取消。' -ForegroundColor Yellow
    exit 1
}

$hash = [System.Security.Cryptography.MD5]::Create()
try {
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($plain)
    $md5 = ([System.BitConverter]::ToString($hash.ComputeHash($bytes))).Replace('-', '').ToLowerInvariant()
} finally {
    $hash.Dispose()
    $plain = $null
}

$content = @(
    ("NAPCAT_QUICK_ACCOUNT=" + $account),
    ("NAPCAT_QUICK_PASSWORD_MD5=" + $md5)
)
Set-Content -LiteralPath $envFile -Value $content -Encoding UTF8

# 尽量收紧权限：只允许当前用户读写
try {
    & icacls "$envFile" /inheritance:r /grant:r "$($env:USERNAME):(R,W)" | Out-Null
} catch {
}

Write-Host ''
Write-Host ('已保存到：{0}' -f $envFile) -ForegroundColor Green
Write-Host ('QQ 号：{0}' -f $account)
Write-Host ('密码 MD5：{0}...' -f $md5.Substring(0, 8))
Write-Host '提示：MD5 等同于登录凭据，请不要把 login.env 发给别人。' -ForegroundColor Yellow
Write-Host '下次开机自启时会自动加载它；如果快速登录失效，NapCat 会用密码自动登录。'
