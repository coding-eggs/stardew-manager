[CmdletBinding()]
param(
    [string]$QtRoot = (Join-Path $PSScriptRoot '..\local\Qt\6.8.3\msvc2022_64'),
    [switch]$Run
)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'build.ps1') -QtRoot $QtRoot -SkipTests
if ($Run) {
    $folder = Join-Path $PSScriptRoot '..\local\FarmModsNative'
    Start-Process -FilePath (Join-Path $folder 'FarmMods2.exe') -ArgumentList '--demo' -WorkingDirectory $folder
}
