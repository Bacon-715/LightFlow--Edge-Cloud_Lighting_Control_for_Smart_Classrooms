# Run in an activated ESP-IDF PowerShell. Only compiles, never probes a serial port.
param([Parameter(Mandatory=$true)][string]$Output, [string]$Defaults)
$ErrorActionPreference = 'Stop'
if (-not $env:IDF_PATH) { throw 'Activate ESP-IDF first.' }
$dest = [IO.Path]::GetFullPath($Output)
if (Test-Path -LiteralPath $dest) { throw 'Choose a new output directory.' }
$work = Join-Path ([IO.Path]::GetTempPath()) ("lf2-" + [guid]::NewGuid().ToString('N'))
$project = Join-Path $work 'offline'
$shared = Join-Path $work 'main'
New-Item -ItemType Directory -Path $dest,$project,$shared,(Join-Path $project 'main') | Out-Null
foreach ($name in 'CMakeLists.txt','sdkconfig.defaults','main/CMakeLists.txt','main/Kconfig.projbuild','main/offline_main.cpp') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "offline/$name") -Destination (Join-Path $project $name)
}
foreach ($name in 'lf5_wire.h','offline.hpp','protocol.hpp') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "main/$name") -Destination $shared
}
if ($Defaults) {
    $custom=Get-Content -LiteralPath $Defaults | Where-Object { $_ -match '^CONFIG_LF_[A-Z_]+=(?:[0-9]+|y|n)$' }
    if (-not $custom) { throw 'No LightFlow overrides.' }
    Add-Content -LiteralPath (Join-Path $project 'sdkconfig.defaults') -Encoding ascii -Value $custom
}
$env:IDF_TARGET='esp32s3'
Write-Output "Build directory $project"
Push-Location -LiteralPath $project
try {
    & python (Join-Path $env:IDF_PATH 'tools/idf.py') build *> (Join-Path $dest 'build.log')
    if ($LASTEXITCODE) { Get-Content (Join-Path $dest 'build.log') -Tail 18; throw 'Firmware build failed.' }
    foreach ($file in 'lightflow_offline.bin','lightflow_offline.elf','bootloader/bootloader.bin','partition_table/partition-table.bin','flasher_args.json','flash_args') {
        $source=Join-Path 'build' $file
        $target=Join-Path $dest $file
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
        Copy-Item -LiteralPath $source -Destination $target
    }
    Copy-Item -LiteralPath sdkconfig -Destination $dest
    Get-ChildItem -Path $dest -File -Recurse -Filter '*.bin' |
        Get-FileHash -Algorithm SHA256 | Select-Object Hash,@{Name='file';Expression={Split-Path $_.Path -Leaf}} |
        ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $dest 'sha256.json')
    Write-Output "ESP32-S3 build completed in $dest"
} finally { Pop-Location }
