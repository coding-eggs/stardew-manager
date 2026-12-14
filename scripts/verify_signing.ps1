# Only the four FarmMods artifacts may be submitted to SignPath.
param(
    [Parameter(Mandatory)][ValidateSet('plugin','programs','installer')][string]$Stage,
    [Parameter(Mandatory)][ValidateSet('prepare','accept','verify')][string]$Mode,
    [Parameter(Mandatory)][ValidatePattern('^[0-9]+\.[0-9]+\.[0-9]+$')][string]$Version
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$paths = @{
    plugin    = @('src\SaveLink\FarmMods.SaveLink.dll')
    programs  = @('FarmMods.exe', 'local\release\sdv.exe')
    installer = @('local\release\FarmMods-Setup.exe')
}
$inbox = Join-Path $root "local\to-sign\$Stage"
$outbox = Join-Path $root "local\signed\$Stage"
if ($Mode -eq 'prepare') {
    [void](New-Item -ItemType Directory -Path $inbox)
}
function Assert-Artifact([string]$Path, [bool]$RequireSignature) {
    $file = Get-Item -LiteralPath $Path
    if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Expected a regular file at $Path"
    }
    if ($file.VersionInfo.ProductName.Trim() -cne 'FarmMods' -or $file.VersionInfo.ProductVersion.Trim() -cne $Version) {
        throw "Wrong product or version in $Path"
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($RequireSignature) {
        if ($signature.Status -ne 'Valid' -or !$signature.SignerCertificate -or !$signature.TimeStamperCertificate) {
            throw "Missing, invalid or untimestamped signature in $Path"
        }
        $publisher = $signature.SignerCertificate.GetNameInfo('SimpleName', $false)
        if ($publisher -cne 'SignPath Foundation') { throw "Unexpected publisher on $Path" }
    } elseif ($signature.Status -ne 'NotSigned') {
        throw "Only unsigned build outputs may be submitted: $Path"
    }
}
foreach ($rel in $paths[$Stage]) {
    $path = Join-Path $root $rel
    $name = Split-Path -Leaf $path
    if ($Mode -eq 'prepare') {
        Assert-Artifact $path $false
        Copy-Item -LiteralPath $path -Destination (Join-Path $inbox $name)
    } elseif ($Mode -eq 'accept') {
        $signed = Join-Path $outbox $name
        Assert-Artifact $signed $true
        Copy-Item -LiteralPath $signed -Destination $path -Force
        Assert-Artifact $path $true
    } else {
        Assert-Artifact $path $true
    }
}
