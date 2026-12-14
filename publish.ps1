$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$root=(Resolve-Path -LiteralPath $PSScriptRoot).Path
$built=(Resolve-Path -LiteralPath '.\local\release\FarmMods.exe').Path
$current=Join-Path $root 'FarmMods.exe'
$backup=Join-Path $root ('local\release\previous-'+[Guid]::NewGuid().ToString('N')+'.exe')
if ((Get-Item -LiteralPath '.\local').Attributes -band [IO.FileAttributes]::ReparsePoint -or
    (Get-Item -LiteralPath '.\local\release').Attributes -band [IO.FileAttributes]::ReparsePoint -or
    $built -ne (Join-Path $root 'local\release\FarmMods.exe')) { throw 'Invalid release directory' }
$temp=Join-Path $root ('.FarmMods-'+[Guid]::NewGuid().ToString('N')+'.tmp')
Copy-Item -LiteralPath $built -Destination $temp
$hash=(Get-FileHash -LiteralPath $built).Hash
if ((Get-FileHash -LiteralPath $temp).Hash -ne $hash) { throw 'Staged copy failed verification' }
if (Test-Path -LiteralPath $current) {
    if ((Get-Item -LiteralPath $current).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Invalid existing exe' }
    Move-Item -LiteralPath $current -Destination $backup
}
try { Move-Item -LiteralPath $temp -Destination $current }
catch {
    if ((Test-Path -LiteralPath $backup) -and !(Test-Path -LiteralPath $current)) {
        Move-Item -LiteralPath $backup -Destination $current
    }
    throw
}
if ((Get-FileHash -LiteralPath $current).Hash -ne $hash) { throw 'Published copy failed verification' }
Write-Output "Published $current"
