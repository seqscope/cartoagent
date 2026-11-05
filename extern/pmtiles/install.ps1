# Download the prebuilt go-pmtiles CLI (https://github.com/protomaps/go-pmtiles) for Windows into
# extern\pmtiles\bin\pmtiles.exe, where cartoagent looks first. PowerShell counterpart of install.sh.
#   powershell -ExecutionPolicy Bypass -File extern\pmtiles\install.ps1 [-Force] [-Version 1.31.2]
param(
    [string]$Version = $(if ($env:PMTILES_VERSION) { $env:PMTILES_VERSION } else { "1.31.2" }),
    [switch]$Force
)
$ErrorActionPreference = "Stop"
$Dir = $PSScriptRoot
$Bin = Join-Path $Dir "bin\pmtiles.exe"

$Arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "arm64" } else { "x86_64" }
$Asset = "go-pmtiles_${Version}_Windows_${Arch}.zip"

if ((Test-Path $Bin) -and -not $Force) {
    $have = & $Bin version 2>$null | Select-Object -First 1
    if ($have -match "pmtiles $([regex]::Escape($Version)),") {
        Write-Host "[pmtiles] ${have}: $Bin"
        exit 0
    }
}

$Url = "https://github.com/protomaps/go-pmtiles/releases/download/v${Version}/${Asset}"
$Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ([System.Guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $Tmp | Out-Null
try {
    Write-Host "[pmtiles] downloading $Url"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $Url -OutFile (Join-Path $Tmp $Asset) -UseBasicParsing
    Expand-Archive -Path (Join-Path $Tmp $Asset) -DestinationPath (Join-Path $Tmp "x") -Force
    $Found = Get-ChildItem -Path (Join-Path $Tmp "x") -Recurse -Filter "pmtiles.exe" | Select-Object -First 1
    if (-not $Found) { throw "[pmtiles] pmtiles.exe not found in $Asset" }
    New-Item -ItemType Directory -Path (Join-Path $Dir "bin") -Force | Out-Null
    Move-Item -Path $Found.FullName -Destination $Bin -Force
} finally {
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}
$have = & $Bin version | Select-Object -First 1
Write-Host "[pmtiles] ${have}: $Bin"
