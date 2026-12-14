# 影响范围仅限商店打包。只修改临时清单，保留源模板、独立 EXE 和已有配置。
[CmdletBinding()]
param(
    [switch]$Interactive,
    [string]$IdentityName,
    [string]$Publisher,
    [string]$PublisherDisplayName,
    [string]$DisplayName,
    [string]$Version
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root '发票合并打印助手.exe'
$output = Join-Path $PSScriptRoot 'InvoiceMergePrint.msix'
[xml]$manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'Package.appxmanifest') -Raw -Encoding UTF8
$identity = $manifest.Package.Identity
$properties = $manifest.Package.Properties

if ($Interactive) {
    Write-Host '请打开 Partner Center 中已创建的 MSIX 应用。在“产品标识”页复制前三项，按回车确认每项。'
    $IdentityName = Read-Host '1. Package/Identity/Name'
    $Publisher = Read-Host '2. Package/Identity/Publisher（包含 CN=）'
    $PublisherDisplayName = Read-Host '3. Package/Properties/PublisherDisplayName（发布者显示名称）'
    $DisplayName = Read-Host '4. 此应用已预留的商店名称（保持大小写及空格）'
    $Version = Read-Host "5. 四段版本号，末段为 0。首次可按回车使用 $($identity.Version)"
    if (-not $DisplayName.Trim() -or -not $IdentityName.Trim() -or -not $Publisher.Trim() -or -not $PublisherDisplayName.Trim()) {
        throw '前四项均需填写。请从同一个应用复制标识和预留名称。'
    }
}
if ($IdentityName) { $identity.SetAttribute('Name', $IdentityName.Trim()) }
if ($Publisher) { $identity.SetAttribute('Publisher', $Publisher.Trim()) }
if ($Version) { $identity.SetAttribute('Version', $Version.Trim()) }
if ($PublisherDisplayName) { $properties.PublisherDisplayName = $PublisherDisplayName.Trim() }
if ($DisplayName) { $properties.DisplayName = $DisplayName.Trim() }
$visual = $manifest.SelectSingleNode("//*[local-name()='VisualElements']")
$visual.SetAttribute('DisplayName', $properties.DisplayName)

if ($identity.Name -eq 'YourCompany.InvoiceMergePrint' -or $identity.Publisher -eq 'CN=Your Publisher' -or
    $properties.PublisherDisplayName -eq 'Your Company' -or -not $properties.PublisherDisplayName -or -not $properties.DisplayName) {
    throw '仍有示例标识或空白名称。请双击“生成商店安装包.bat”填写 Partner Center 的实际信息。'
}
if ($identity.Name -notmatch '^[A-Za-z0-9.-]{3,50}$' -or $identity.Publisher -notmatch '^CN=\S') {
    throw '请检查 Name 和 Publisher 格式。请勿粘贴 Store ID 或包系列名称。'
}
if ($identity.Version -notmatch '^\d{1,5}\.\d{1,5}\.\d{1,5}\.0$' -or
    ([version]$identity.Version).Major -lt 1 -or ($identity.Version.Split('.') | Where-Object { [int]$_ -gt 65535 })) {
    throw '版本号应为四段数字，每段不超过 65535，首段大于 0，末段为 0。例如 1.0.1.0。'
}
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw '请先运行“构建EXE.bat”。' }
$makeappx = (Get-Command MakeAppx.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (-not $makeappx) {
    $patterns = @(
        "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\MakeAppx.exe",
        "$env:LOCALAPPDATA\InvoicePrintAssistant\BuildTools\*\bin\*\x64\MakeAppx.exe"
    )
    $makeappx = (Get-ChildItem -Path $patterns -File -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1).FullName
}
if (-not $makeappx) { throw '没有找到 MakeAppx.exe，请安装 Windows SDK 的应用打包工具。' }

# 只打包白名单文件。对应源码在 GitHub 单独提供，安装包中不复制源码 ZIP 或用户数据。
$work = Join-Path $PSScriptRoot ('.msix-' + [guid]::NewGuid().ToString('N'))
$stage = Join-Path $work 'stage'
$assets = Join-Path $stage 'Assets'
$package = Join-Path $work 'InvoiceMergePrint.msix'
New-Item -ItemType Directory -Path $work | Out-Null
try {
    New-Item -ItemType Directory -Path $assets -Force | Out-Null
    Copy-Item -LiteralPath $exe -Destination (Join-Path $stage 'InvoiceMergePrint.exe')
    $manifest.Save((Join-Path $stage 'AppxManifest.xml'))
    foreach ($logo in @('StoreLogo','Square44x44Logo','Square71x71Logo','Square150x150Logo','Square310x310Logo','Wide310x150Logo')) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot "Assets\$logo.png") -Destination $assets
    }
    & $makeappx pack /d $stage /p $package /o
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $package -PathType Leaf)) { throw "MakeAppx 打包失败，退出码 $LASTEXITCODE。" }
    Copy-Item -LiteralPath $package -Destination $output -Force
    Write-Host "`n已生成 $output" -ForegroundColor Green
    Write-Host "应用 $($properties.DisplayName)    版本 $($identity.Version)    x64"
    Write-Host '请在 Partner Center 本次提交的“程序包”中上传此 MSIX，商店负责签名。'
} finally {
    $resolved = (Resolve-Path -LiteralPath $work).ProviderPath
    if ((Split-Path -Parent $resolved) -eq (Resolve-Path -LiteralPath $PSScriptRoot).ProviderPath -and
        (Split-Path -Leaf $resolved) -match '^\.msix-[a-f0-9]{32}$' -and
        -not ((Get-Item -LiteralPath $resolved -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
