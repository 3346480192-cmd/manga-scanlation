# Convert a verified lightweight kit into a transfer folder. No network or engine execution.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Volumes,
    [Parameter(Mandatory=$true)][string]$Out,
    [ValidateSet('cuda13.0','cuda12.6','rocm7.2.1','cpu')][string]$Variant='cuda13.0'
)
Set-StrictMode -Version Latest
# A Python or cmd parent can pass PowerShell 7 modules to Windows PowerShell 5.
if ($PSVersionTable.PSEdition -eq 'Desktop') {
    Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Utility\Microsoft.PowerShell.Utility.psd1') -Force -ErrorAction Stop
}
$ErrorActionPreference='Stop'
$index=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($index.offline) {throw '已经包含离线引擎'}
if (Test-Path -LiteralPath $Out) {throw '目标已存在，未覆盖'}
$source=Get-Item -LiteralPath $Volumes
$release="$Variant-v3.0.4"
$parts=@($index.volumes.$Variant)
$inputs=@()
for ($i=0; $i -lt $parts.Count; ++$i) {
    $name="manga-translator-$release.7z." + ($i+1).ToString('000')
    $f=Get-Item -LiteralPath (Join-Path $source.FullName $name)
    if ($f.Length -ne $parts[$i].size -or
        (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash -ne $parts[$i].sha256) {
        throw "分卷损坏或版本不符 $name"
    }
    $inputs+=$f.FullName
}
if (!$inputs.Count) {throw '没有可用分卷'}
$target=[IO.Path]::GetFullPath($Out)
$tmp=$target+'.partial-'+[guid]::NewGuid().ToString('N')
[void][IO.Directory]::CreateDirectory((Join-Path $tmp 'offline'))
foreach ($entry in $index.files.PSObject.Properties) {
    $key=$entry.Name
    if ($key -notmatch '^[a-zA-Z0-9_. /-]+$' -or $key -match '(^|/)\.\.(/|$)|^/') {throw '清单路径异常'}
    $dest=Join-Path $tmp $key
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($dest))
    [IO.File]::Copy((Join-Path $PSScriptRoot $key), $dest, $false)
    if ((Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash -ne $entry.Value) {throw "清单校验失败 $key"}
}
$archive=Join-Path $tmp 'offline\engine.7z'
$outputStream=[IO.File]::Open($archive, 'CreateNew','Write','None')
try {
    foreach ($inputFile in $inputs) {
        $stream=[IO.File]::OpenRead($inputFile)
        try { $stream.CopyTo($outputStream) } finally { $stream.Dispose() }
    }
} finally { $outputStream.Dispose() }
$index.offline=$release
$index.files | Add-Member -MemberType NoteProperty -Name 'offline/engine.7z' -Value (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
[IO.File]::WriteAllText((Join-Path $tmp 'manifest.json'), ($index | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))
[IO.Directory]::Move($tmp,$target)
Write-Host "已生成可整目录复制的离线包 $target 。请在目标电脑运行 Setup.cmd。"
