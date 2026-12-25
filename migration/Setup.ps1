[CmdletBinding()]
param(
    [string]$Engine,
    [string]$Destination = (Join-Path $HOME '.codex\skills\manga-scanlation'),
    [string]$DataDir = (Join-Path $env:LOCALAPPDATA 'MangaScanlation'),
    [switch]$Cpu,
    [switch]$CheckOnly,
    [switch]$CheckUpscale,
    [switch]$NonInteractive
)
Set-StrictMode -Version Latest
# A Python or cmd parent can pass PowerShell 7 modules to Windows PowerShell 5.
if ($PSVersionTable.PSEdition -eq 'Desktop') {
    Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Utility\Microsoft.PowerShell.Utility.psd1') -Force -ErrorAction Stop
}
$ErrorActionPreference = 'Stop'
$base = Join-Path $PSScriptRoot 'manga-scanlation'
$index = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$Destination = [IO.Path]::GetFullPath($Destination)
$DataDir = [IO.Path]::GetFullPath($DataDir)
if (($DataDir + '\').StartsWith(($Destination + '\'),[StringComparison]::OrdinalIgnoreCase)) {
    throw '请把数据和试跑报告放在技能目录外'
}

function Find-EnginePython([string]$Root) {
    foreach ($relative in $index.interpreters) {
        $item = Join-Path $Root $relative
        if (Test-Path -LiteralPath $item -PathType Leaf) {return $item}
    }
}

function Test-KitFile([string]$File, [string]$Expected) {
    if (!(Test-Path -LiteralPath $File -PathType Leaf) -or
        ((Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -ne $Expected)) {
        throw "文件缺失或校验失败，请重新解压完整迁移包。$File"
    }
}

function Publish-InstallDirectory([string]$Source, [string]$Target) {
    # Windows can hold a handle briefly after a large archive is extracted.
    for ($attempt=0; $attempt -le 12; $attempt++) {
        try {
            [IO.Directory]::Move($Source, $Target)
            return
        } catch {
            if ($attempt -eq 12 -or (Test-Path -LiteralPath $Target) -or
                !(Test-Path -LiteralPath $Source -PathType Container)) { throw }
            Start-Sleep -Milliseconds 750
        }
    }
}

function Expand-OfflineEngine([string]$Target) {
    if (Test-Path -LiteralPath $Target) {throw "禁止覆盖已有引擎。请用 -Engine 指定可用目录。$Target"}
    $new = "$Target.partial-$([guid]::NewGuid().ToString('N'))"
    [void][IO.Directory]::CreateDirectory($new)
    $archive = Join-Path $PSScriptRoot 'offline\engine.7z'
    $seven = Join-Path $env:ProgramFiles '7-Zip\7z.exe'
    if (Test-Path -LiteralPath $seven) {
        & $seven x '-bso0' '-bsp0' "-o$new" $archive
    } else {
        & "$env:SystemRoot\System32\tar.exe" -xf $archive -C $new
    }
    if ($LASTEXITCODE -ne 0 -or !(Find-EnginePython $new)) {
        throw "引擎解压失败。请检查空间、路径长度和 7-Zip，保留现场 $new"
    }
    # Only populate the newly extracted engine. Never patch an existing installation.
    foreach ($item in $index.files.PSObject.Properties) {
        if (!$item.Name.StartsWith('offline/models/')) {continue}
        $rel = $item.Name.Substring('offline/'.Length)
        if ($rel -notmatch '^models/(inpainting/lama_large_512px\.ckpt|upscaling/mangajanai/2x_(MangaJaNai_[0-9]+p_V1_ESRGAN_[0-9]+k|IllustrationJaNai_V1_ESRGAN_120k)\.pth)$') {
            throw "未核准的模型路径 $rel"
        }
        $to = Join-Path $new $rel
        if (!(Test-Path -LiteralPath $to)) {
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($to))
            [IO.File]::Copy((Join-Path $PSScriptRoot $item.Name), $to, $false)
        }
        Test-KitFile $to $item.Value
    }
    if ($index.files.PSObject.Properties['offline/MODELS.md']) {
        [IO.File]::Copy((Join-Path $PSScriptRoot 'offline/MODELS.md'), (Join-Path $new 'models/SCANLATION-MODELS.md'), $false)
    }
    if ($index.files.PSObject.Properties['offline/CC-BY-NC-SA-4.0.txt']) {
        [IO.File]::Copy((Join-Path $PSScriptRoot 'offline/CC-BY-NC-SA-4.0.txt'), (Join-Path $new 'models/CC-BY-NC-SA-4.0.txt'), $false)
    }
    Publish-InstallDirectory $new $Target
}

if (!$CheckOnly -and (Test-Path -LiteralPath $Destination)) {
    throw "目标已存在，未覆盖任何文件。请用 -CheckOnly 试跑，或用 -Destination 指向新的空路径。$Destination"
}
Write-Host "正在核对文件和字体 SHA-256。基线 $($index.revision)"
$payload = @()
foreach ($entry in $index.files.PSObject.Properties) {
    $key = $entry.Name
    if ($key -notmatch '^[a-zA-Z0-9_. /-]+$' -or $key -match '(^|/)\.\.(/|$)|^/') {throw "清单路径异常 $key"}
    Test-KitFile (Join-Path $PSScriptRoot $key) $entry.Value
    if ($key.StartsWith('manga-scanlation/')) { $payload += $key.Substring('manga-scanlation/'.Length) }
}
foreach ($required in @('SKILL.md','scripts/migration_check.py','scripts/scanlation_runtime.py',
                        'scripts/runtime.ps1','references/windows-migration.md','scripts/run_local_guarded.py',
                        'scripts/scanlation_helper.py')) {
    if ($payload -notcontains $required) {throw "清单不完整 $required"}
}
if ($env:SCANLATION_ENGINE -and !$Engine -and !$index.offline) { $Engine = $env:SCANLATION_ENGINE }
if ($index.offline -and ($env:SCANLATION_ENGINE -or $env:SCANLATION_CPU)) {
    throw '检测到环境变量 SCANLATION_ENGINE 或 SCANLATION_CPU。请先检查设置，避免新安装的引擎和设备偏好在使用时被旧值覆盖。'
}
if (!$Engine -and $index.offline) {
    if ($index.offline -notin @('cpu-v3.0.4','cuda12.6-v3.0.4','cuda13.0-v3.0.4','rocm7.2.1-v3.0.4')) {throw '未知离线引擎版本'}
    if ($index.offline -eq 'cpu-v3.0.4') { $Cpu = [switch]::Present }
    $Engine = Join-Path $DataDir ('engine-' + $index.offline)
    if (!(Test-Path -LiteralPath $Engine)) {
        if (!$index.files.PSObject.Properties['offline/engine.7z']) {throw '缺少离线引擎校验值'}
        Write-Host "正在安装独立引擎 $Engine"
        Expand-OfflineEngine $Engine
    } elseif (!$NonInteractive) {
        if ((Read-Host "本机已有 $Engine，确认信任并复用？输入 Y") -ne 'Y') {throw '已取消'}
    } else {
        throw "请用 -Engine 显式指定已安装引擎。$Engine"
    }
}
if (!$Engine) {
    if ($NonInteractive) {throw '请用 -Engine 指定可信引擎目录'}
    $paths = @((Join-Path $PSScriptRoot 'manga-translator-ui'), (Join-Path $HOME 'manga-translator-ui'),
               (Join-Path $env:LOCALAPPDATA 'manga-translator-ui'))
    foreach ($drive in [IO.DriveInfo]::GetDrives()) {
        if ($drive.DriveType -eq 'Fixed' -and $drive.IsReady) { $paths += Join-Path $drive.RootDirectory.FullName 'manga-translator-ui' }
    }
    $found = @($paths | Select-Object -Unique | Where-Object { Find-EnginePython $_ })
    for ($i=0; $i -lt $found.Count; $i++) {Write-Host "[$($i+1)] $($found[$i])"}
    if (!$found.Count) {
        Write-Host '未检测到引擎。可从官方发行页获取对应版本，解压后重新运行。'
        Write-Host 'https://github.com/hgmzhn/manga-translator-ui/releases'
    }
    $choice = (Read-Host '选择可信引擎序号，或粘贴引擎根目录（留空退出）').Trim().Trim('"')
    if (!$choice) {throw '已取消'}
    if ($choice -match '^[1-9][0-9]*$') { $Engine = $found[[int]$choice - 1] } else { $Engine = $choice }
}
if ($Engine -notmatch '^(?:[A-Za-z]:[\\/]|\\\\)') {throw '引擎必须使用绝对路径'}
if (!(Test-Path -LiteralPath $Engine -PathType Container)) {throw "找不到引擎目录，请检查 -Engine 参数。$Engine"}
$Engine = (Get-Item -LiteralPath $Engine).FullName
$python = Find-EnginePython $Engine
if (!$python) {throw "缺少引擎专用 Python。请解压完整引擎或修复 .venv。$Engine"}
foreach ($path in @($DataDir,$Destination)) {
    if (($path + '\').StartsWith(($Engine + '\'), [StringComparison]::OrdinalIgnoreCase)) {throw '安装目录和报告不能放入引擎'}
}
$token = [guid]::NewGuid().ToString('N')
$log = Join-Path $DataDir "checks\$token"
$stage = if ($CheckOnly) {Join-Path $DataDir "trial\$token"} else {"$Destination.pending-$token"}
if (Test-Path -LiteralPath $stage) {throw '暂存目录冲突'}
[void][IO.Directory]::CreateDirectory($stage)
foreach ($name in $payload) {
    if ($name -eq 'SKILL.md') {continue}
    $copy = Join-Path $stage $name
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($copy))
    [IO.File]::Copy((Join-Path $base $name), $copy, $false)
    Test-KitFile $copy $index.files.("manga-scanlation/" + $name)
}
$local = @{schema=1; engine=$Engine; cpu=$Cpu.IsPresent; revision=$index.revision}
[IO.File]::WriteAllText((Join-Path $stage 'runtime.local.json'), ($local | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
$pending = $stage
if (!$CheckOnly) {
    # Resolve fonts at their permanent paths. SKILL.md is the activation marker.
    Publish-InstallDirectory $stage $Destination
    $stage = $Destination
}
Write-Host "解释器 $python"
Write-Host "正在试跑本地 OCR、去字、嵌字与质检。报告 $log"
$oldEngine=$env:SCANLATION_ENGINE
$oldCpu=$env:SCANLATION_CPU
try {
    $env:SCANLATION_ENGINE=$null
    $env:SCANLATION_CPU=$null
    $extra = @()
    if ($CheckUpscale -or ($index.offline -and $index.files.PSObject.Properties['offline/models/upscaling/mangajanai/2x_IllustrationJaNai_V1_ESRGAN_120k.pth'])) {
        $extra += '--check-upscale'
        Write-Host '额外试跑黑白与彩色两张 2× 放大样张。CPU 运行需要更长时间。'
    }
    & $python -B -X utf8 -I (Join-Path $stage 'scripts\migration_check.py') --out $log @extra
    if ($LASTEXITCODE -ne 0) {throw "试跑失败，未启用技能。检查 $log\result.json 和各步 stderr，参看 README.md"}
    $report = Get-Content -LiteralPath (Join-Path $log 'result.json') -Encoding UTF8 -Raw | ConvertFrom-Json
    if ($report.pipeline_verified -ne $true) {throw '没有取得完整试跑证据'}
} catch {
    if (!$CheckOnly) { [IO.Directory]::Move($stage, $pending) }
    throw
} finally {
    $env:SCANLATION_ENGINE=$oldEngine
    $env:SCANLATION_CPU=$oldCpu
}
if (!$CheckOnly) {
    [IO.File]::Copy((Join-Path $base 'SKILL.md'), (Join-Path $stage 'SKILL.md'), $false)
    Test-KitFile (Join-Path $stage 'SKILL.md') $index.files.'manga-scanlation/SKILL.md'
    Write-Host "已安装到 $Destination 。请重新打开 Codex 会话。"
} else {
    Write-Host '仅完成试跑，未注册 Skill。'
}
Write-Host "请目检三栏图 $log\tri\inpaint-001.png 。样张通过不代表全部漫画或所有模型均已验证。"
