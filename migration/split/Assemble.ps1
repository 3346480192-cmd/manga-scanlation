[CmdletBinding()]
param(
    [ValidateSet('cpu','cuda12.6','cuda13.0','rocm7.2.1','original')]
    [string]$Variant = 'cpu',
    [switch]$Download,
    [switch]$Menu,
    [switch]$SkipUpscale,
    [string]$PartsDir,
    [string]$OutputDir
)
Set-StrictMode -Version Latest
# A Python or cmd parent can pass PowerShell 7 modules to Windows PowerShell 5.
if ($PSVersionTable.PSEdition -eq 'Desktop') {
    Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Utility\Microsoft.PowerShell.Utility.psd1') -Force -ErrorAction Stop
}
$ErrorActionPreference = 'Stop'
$Variant = $Variant.ToLowerInvariant()
if (!$PartsDir) { $PartsDir = $PSScriptRoot }
if (!$OutputDir) { $OutputDir = $PSScriptRoot }
Add-Type -AssemblyName System.IO.Compression.FileSystem
$manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'parts.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$expected = '16d2f025c2e5d31902e1fafc3f3ecd76f5ccf905f88073828ce6a13940226466'
if ($manifest.sha256 -ne $expected -or $manifest.size -ne 3885356364 -or $manifest.parts.Count -ne 4) {
    throw '清单不匹配。请重新下载第 01 卷。'
}
$project = 'https://github.com/3346480192-cmd/manga-scanlation/releases/download/v1.0.1/'
$engine = 'https://github.com/hgmzhn/manga-translator-ui/releases/download/v3.0.4/'
$links = @{
    'MangaScanlation-02-LaMa.zip' = $project
    'MangaScanlation-03-MangaJaNai-NC-SA.zip' = $project
}
if ($Menu) {
    Write-Host 'Manga Scanlation  |  Windows x64 离线包生成器'
    Write-Host '适合在联网电脑上备好文件，再整目录复制到目标电脑。请选择目标电脑的配置。'
    try {
        $cards = (Get-CimInstance Win32_VideoController -ErrorAction Stop).Name
        Write-Host "当前电脑显示设备：$($cards -join ' / ')"
    } catch { Write-Host '无法识别本机显卡，可手动选择。' }
    Write-Host '1  CPU 通用版。核显、无独显、不确定型号选此项。'
    Write-Host '2  NVIDIA CUDA 12.6。含 GeForce 10 系。'
    Write-Host '3  NVIDIA CUDA 13.0。含 RTX 50 系，需匹配驱动。'
    Write-Host '4  AMD ROCm 7.2.1 实验版。限官方支持的 Windows 11 硬件。'
    Write-Host '5  精确还原历史 CUDA 13 包。无彩页 2× 权重，新装请选 1 至 4。'
    Write-Host '6  已有完整引擎。用现有引擎安装或试跑，不下载引擎和模型。'
    $choice = (Read-Host '输入序号，留空退出').Trim()
    if (!$choice) {exit 0}
    if ($choice -eq '6') {
        $type = (Read-Host '使用现有引擎：1 CPU / 2 GPU / 留空退出').Trim()
        if (!$type) {exit 0}
        if ($type -notin @('1','2')) {throw '无效选择'}
        $action = (Read-Host '1 仅试跑 / 2 安装至当前用户 / 留空退出').Trim()
        if (!$action) {exit 0}
        if ($action -notin @('1','2')) {throw '无效选择'}
        $kitPath = Join-Path $PSScriptRoot 'Kit'
        if ((Get-FileHash -LiteralPath (Join-Path $kitPath 'manifest.json')).Hash -ne $manifest.template) {throw '模板已更改'}
        $meta = Get-Content -LiteralPath (Join-Path $kitPath 'manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
        $setup = Join-Path $kitPath 'Setup.ps1'
        if ((Get-FileHash -LiteralPath $setup).Hash -ne $meta.files.'Setup.ps1') {throw '安装脚本已更改'}
        & $setup -Cpu:($type -eq '1') -CheckOnly:($action -eq '1')
        exit 0
    }
    if ($choice -notmatch '^[1-5]$') {throw '无效选择'}
    $Variant = @('cpu','cuda12.6','cuda13.0','rocm7.2.1','original')[[int]$choice-1]
    Write-Host '完整包包含仅限非商业使用的 CC BY-NC-SA 4.0 放大权重，见 MODELS.md。'
    if ($Variant -ne 'original') {
        $modelMode = (Read-Host '1 完整版（含黑白和彩色放大） / 2 不带放大模型 / 留空退出').Trim()
        if (!$modelMode) {exit 0}
        if ($modelMode -notin @('1','2')) {throw '无效选择'}
        $SkipUpscale = $modelMode -eq '2'
    }
    $network = (Read-Host '1 联网从 GitHub 补齐缺失分卷 / 2 只用本地文件 / 留空退出').Trim()
    if (!$network) {exit 0}
    if ($network -notin @('1','2')) {throw '无效选择'}
    $Download = $network -eq '1'
}
if ($Variant -eq 'original' -and $SkipUpscale) {throw '历史原包必须包含第 03 卷'}
foreach ($name in @('MODELS.md','CC-BY-NC-SA-4.0.txt')) {
    if ((Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $name)).Hash -ne $manifest.notices.$name) {
        throw "许可说明损坏 $name"
    }
}
$template = Join-Path $PSScriptRoot 'Kit'
$templateFile = Join-Path $template 'manifest.json'
if ((Get-FileHash -LiteralPath $templateFile -Algorithm SHA256).Hash -ne $manifest.template) {throw '安装模板已更改'}
$index = Get-Content -LiteralPath $templateFile -Raw -Encoding UTF8 | ConvertFrom-Json
$device = if ($Variant -eq 'original') { 'cuda13.0' } else { $Variant }
$volumes = @($index.volumes.$device)
$needed = @($manifest.parts[0])
if (!$SkipUpscale) { $needed += $manifest.parts[1] }
$engines = @()
for ($i=0; $i -lt $volumes.Count; $i++) {
    $leaf = "manga-translator-$device-v3.0.4.7z." + ($i+1).ToString('000')
    $links[$leaf] = $engine
    $needed += [pscustomobject]@{name=$leaf;size=$volumes[$i].size;sha256=$volumes[$i].sha256}
    $engines += $leaf
}
$PartsDir = [IO.Path]::GetFullPath($PartsDir)
$OutputDir = [IO.Path]::GetFullPath($OutputDir)
[void][IO.Directory]::CreateDirectory($OutputDir)
$dest = Join-Path $OutputDir 'MangaScanlation-Offline-CUDA13-0035318.zip'
if ($Variant -ne 'original') {
    $suffix = if ($SkipUpscale) {'Standard'} else {'Full'}
    $dest = Join-Path $OutputDir "MangaScanlation-$suffix-$Variant"
}

function Confirm-Part([string]$Path, $Record) {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf) -or (Get-Item -LiteralPath $Path).Length -ne $Record.size) {
        throw "文件缺失或大小不符，请补全 $Path"
    }
    if ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $Record.sha256) {
        throw "SHA-256 不匹配，请另存正确版本再试。未覆盖原文件。$Path"
    }
}
if (Test-Path -LiteralPath $dest) {
    if ($Variant -ne 'original') {throw "目标已存在，未覆盖。若之前已生成，请直接运行 $dest\Setup.cmd。"}
    Confirm-Part $dest $manifest
    Write-Host "已存在核验通过的完整包，无需再次合并。$dest"
    exit 0
}

if (!$SkipUpscale) {Write-Host '非商业离线包。MangaJaNai V1 按 CC BY-NC-SA 4.0 提供，详见 MODELS.md。'}
Write-Host "目标：$dest"
if ($Download) {
    Write-Host '只从各自的 GitHub Releases 下载缺失分卷，不安装也不执行下载内容。'
    [void][IO.Directory]::CreateDirectory($PartsDir)
}
$files = @{}
foreach ($part in $needed) {
    $name = $part.name
    if (!$links.ContainsKey($name) -or $files.ContainsKey($name)) {throw '分卷名不符合预期'}
    $path = Join-Path $PartsDir $name
    $parentCopy = Join-Path (Split-Path -Parent $PSScriptRoot) $name
    if (!(Test-Path -LiteralPath $path) -and $PartsDir -eq $PSScriptRoot -and (Test-Path -LiteralPath $parentCopy -PathType Leaf)) {
        $path = $parentCopy
    }
    if (!(Test-Path -LiteralPath $path) -and $Download) {
        $url = $links[$name] + $name
        $pending = "$path.partial"
        if (!(Test-Path -LiteralPath $pending) -or (Get-Item -LiteralPath $pending).Length -lt $part.size) {
            Write-Host "下载 $url"
            & "$env:SystemRoot\System32\curl.exe" -q -fL --proto '=https' --proto-redir '=https' --retry 3 --connect-timeout 25 --speed-limit 1024 --speed-time 120 -C - -o $pending $url
            if ($LASTEXITCODE -ne 0) {throw "下载中断。再次运行可续传，或按 README.txt 手动下载 $name"}
        }
        Confirm-Part $pending $part
        [IO.File]::Move($pending,$path)
    } else {
        Confirm-Part $path $part
    }
    $files[$name] = $path
    Write-Host "SHA-256 通过 $name"
}

$tmp = $dest + '.building-' + [guid]::NewGuid().ToString('N')
if ($Variant -ne 'original') {
    [void][IO.Directory]::CreateDirectory($tmp)
    foreach ($prop in $index.files.PSObject.Properties) {
        $key = $prop.Name
        if ($key -notmatch '^[a-zA-Z0-9_. /-]+$' -or $key -match '(^|/)\.\.(/|$)|^/') {throw '模板路径异常'}
        $to = Join-Path $tmp $key
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($to))
        [IO.File]::Copy((Join-Path $template $key),$to,$false)
        if ((Get-FileHash -LiteralPath $to -Algorithm SHA256).Hash -ne $prop.Value) {throw "模板校验失败 $key"}
    }
    $index.offline="$device-v3.0.4"
    foreach ($prop in $manifest.models.PSObject.Properties) {
        $key=$prop.Name
        if ($key -notmatch '^(inpainting/lama_large_512px\.ckpt|upscaling/mangajanai/2x_(MangaJaNai_\d+p_V1_ESRGAN_\d+k|IllustrationJaNai_V1_ESRGAN_120k)\.pth)$') {throw '未核准的权重'}
        $isScale=$key.StartsWith('upscaling/')
        if ($SkipUpscale -and $isScale) {continue}
        $archive=[IO.Compression.ZipFile]::OpenRead($files[$manifest.parts[[int]$isScale].name])
        try {
            $entry=$archive.GetEntry($key)
            if (!$entry -or $entry.Length -gt 250000000) {throw "权重异常 $key"}
            $rel="offline/models/$key"
            $to=Join-Path $tmp $rel
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($to))
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,$to,$false)
            if ((Get-FileHash -LiteralPath $to -Algorithm SHA256).Hash -ne $prop.Value) {throw "权重校验失败 $key"}
            $index.files | Add-Member -MemberType NoteProperty -Name $rel -Value $prop.Value
        } finally { $archive.Dispose() }
    }
    $notices=@('MODELS.md')
    if (!$SkipUpscale) {$notices+='CC-BY-NC-SA-4.0.txt'}
    foreach ($name in $notices) {
        $to=Join-Path $tmp "offline/$name"
        [IO.File]::Copy((Join-Path $PSScriptRoot $name),$to,$false)
        $index.files | Add-Member -MemberType NoteProperty -Name "offline/$name" -Value (Get-FileHash -LiteralPath $to).Hash
    }
    $combined=Join-Path $tmp 'offline/engine.7z'
    $out=[IO.File]::Open($combined,'CreateNew','Write','None')
    try {
        foreach ($leaf in $engines) {
            $stream=[IO.File]::OpenRead($files[$leaf])
            try { $stream.CopyTo($out,1048576) } finally { $stream.Dispose() }
        }
    } finally { $out.Dispose() }
    $index.files | Add-Member -MemberType NoteProperty -Name 'offline/engine.7z' -Value (Get-FileHash -LiteralPath $combined).Hash
    [IO.File]::WriteAllText((Join-Path $tmp 'manifest.json'), ($index | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))
    [IO.Directory]::Move($tmp,$dest)
    Write-Host "组装完成。请将整个文件夹复制到目标电脑，在目标机运行 $dest\Setup.cmd"
    exit 0
}
$out = [IO.File]::Open($tmp, 'CreateNew', 'Write', 'None')
try {
    foreach ($item in $manifest.segments) {
        $start = $out.Position
        $archive = $null
        $stream = $null
        try {
            switch ($item.kind) {
                'font' {
                    if ($item.name -notmatch '^manga-scanlation/portable-fonts/[a-zA-Z0-9_-]+\.(ttf|otf)$') {throw '异常字体名'}
                    $file = Join-Path $template $item.name
                    Confirm-Part $file $item
                    $stream = [IO.File]::OpenRead($file)
                }
                'local' {
                    if ($item.name -notmatch '^frames/[0-9]{2}\.bin$') {throw '异常片段名'}
                    $file = Join-Path $PSScriptRoot $item.name
                    Confirm-Part $file $item
                    $stream = [IO.File]::OpenRead($file)
                }
                'volume' {
                    if (!$files.ContainsKey($item.name)) {throw '缺少引擎分卷'}
                    $stream = [IO.File]::OpenRead($files[$item.name])
                }
                'zip' {
                    if (!$files.ContainsKey($item.part)) {throw '缺少模型分卷'}
                    $archive = [IO.Compression.ZipFile]::OpenRead($files[$item.part])
                    $entry = $archive.GetEntry($item.name)
                    if (!$entry -or $entry.Length -ne $item.size) {throw "模型不完整 $($item.name)"}
                    $stream = $entry.Open()
                }
                default {throw '未知片段类型'}
            }
            $stream.CopyTo($out,1048576)
            if ($out.Position - $start -ne $item.size) {throw '片段长度不符'}
        } finally {
            if ($stream) { $stream.Dispose() }
            if ($archive) { $archive.Dispose() }
        }
    }
} finally { $out.Dispose() }
Confirm-Part $tmp $manifest
[IO.File]::Move($tmp,$dest)
Write-Host "完整包校验通过 $expected"
Write-Host "已生成 $dest"
Write-Host '请将本目录的 LICENSE、MODELS.md 和 CC-BY-NC-SA-4.0.txt 一并保留。全部解压后运行 Setup.cmd。'
