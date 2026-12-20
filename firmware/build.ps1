# Build only. No serial, eFuse, flash or system environment changes.
[CmdletBinding()]
param(
    [string]$IdfPath = 'D:\ESP',
    [string]$ToolsPath = (Join-Path $env:USERPROFILE '.espressif'),
    [string]$IdfPython = '',
    [string]$StageParent = $env:TEMP
)

$ErrorActionPreference = 'Stop'
if (!$IdfPython) {
    $IdfPython = Join-Path $ToolsPath 'python_env\idf5.5_py3.12_env\Scripts\python.exe'
}
$exportTool = Join-Path $IdfPath 'tools\idf_tools.py'
$idfTool = Join-Path $IdfPath 'tools\idf.py'
foreach ($file in @($exportTool,$idfTool,$IdfPython)) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing file: $file" }
}
$stage = Join-Path $StageParent ('LightFlow-' + [IO.Path]::GetRandomFileName())
New-Item -Path $stage -ItemType Directory | Out-Null
foreach ($file in @('CMakeLists.txt','sdkconfig.defaults','main')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $stage -Recurse
}
$previous = @{}
function Set-LightFlowBuildVariable([string]$Key, [string]$Value) {
    if (!$previous.ContainsKey($Key)) {
        $previous[$Key] = [Environment]::GetEnvironmentVariable($Key,'Process')
    }
    [Environment]::SetEnvironmentVariable($Key,$Value,'Process')
}
Push-Location -LiteralPath $stage
try {
    Set-LightFlowBuildVariable 'IDF_PATH' $IdfPath
    Set-LightFlowBuildVariable 'IDF_TOOLS_PATH' $ToolsPath
    Set-LightFlowBuildVariable 'IDF_TOOLS_JSON' (Join-Path $IdfPath 'tools\tools.json')
    Set-LightFlowBuildVariable 'IDF_TARGET' 'esp32s3'
    Set-LightFlowBuildVariable 'PYTHONUTF8' '1'
    Set-LightFlowBuildVariable 'PYTHONIOENCODING' 'utf-8'
    Set-LightFlowBuildVariable 'PATH' ((Split-Path -Path $IdfPython -Parent) + ';' + $env:PATH)
    $values = & $IdfPython -B $exportTool export --format key-value
    if ($LASTEXITCODE -ne 0) { throw 'ESP-IDF environment export failed.' }
    foreach ($entry in $values) {
        if ($entry -match '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
            Set-LightFlowBuildVariable $Matches[1] ($Matches[2].Replace('%PATH%', $env:PATH))
        }
    }
    & $IdfPython -B $idfTool build
    if ($LASTEXITCODE -ne 0) { throw "Build failed in $stage" }
    Write-Output "Build directory: $stage\build"
} finally {
    Pop-Location
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key,$previous[$key],'Process')
    }
}
