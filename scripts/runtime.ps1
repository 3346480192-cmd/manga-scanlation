# Dot-source this file to resolve the Python interpreter before invoking the helper.
$scanlationBinding = Join-Path (Split-Path -Parent $PSScriptRoot) 'runtime.local.json'
$scanlationRoot = $env:SCANLATION_ENGINE
if (!$scanlationRoot) {
    if (Test-Path -LiteralPath $scanlationBinding) {
        $scanlationRoot = (Get-Content -LiteralPath $scanlationBinding -Raw -Encoding UTF8 | ConvertFrom-Json).engine
    } else {
        $scanlationRoot = 'D:\manga-translator-ui'
    }
}
if ($scanlationRoot -notmatch '^(?:[A-Za-z]:[\\/]|\\\\)') {throw 'Invalid absolute engine path'}
$scanlationPython = $null
foreach ($candidate in @('.venv/Scripts/python.exe','packaging/python/python.exe','python/python.exe',
                         'runtime/python.exe','python_embeded/python.exe','venv/Scripts/python.exe')) {
    $pathToCheck = Join-Path $scanlationRoot $candidate
    if (Test-Path -LiteralPath $pathToCheck -PathType Leaf) {
        $scanlationPython = $pathToCheck
        break
    }
}
if (!$scanlationPython) {throw "No engine interpreter found in $scanlationRoot"}
$scanlationHelper = Join-Path $PSScriptRoot 'scanlation_helper.py'
$scanlationLauncher = Join-Path $PSScriptRoot 'run_local_guarded.py'
