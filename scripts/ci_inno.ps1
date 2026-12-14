# Provision a pinned compiler on the disposable GitHub runner only.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'This script only installs tools on a GitHub-hosted runner.'
}
$root = Join-Path $env:RUNNER_TEMP 'FarmMods-ISCC'
[void][IO.Directory]::CreateDirectory($root)
function Get-VerifiedDownload([string]$Url, [string]$Name, [string]$Digest) {
    $target = Join-Path $root $Name
    Invoke-WebRequest -Uri $Url -OutFile $target -MaximumRetryCount 3
    if ((Get-FileHash -LiteralPath $target).Hash -ne $Digest) { throw "Unexpected SHA-256 for $Name" }
}
Get-VerifiedDownload 'https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe' 'compiler.exe' 'a549929319f9120716677c685535ca4671e4b937b5fdc87e2585f32d8eb30e8c'
Get-VerifiedDownload 'https://raw.githubusercontent.com/jrsoftware/issrc/is-6_7_4/Files/Languages/Unofficial/ChineseSimplified.isl' 'ChineseSimplified.isl' '7d544b9bb1d142cfa11f2e5d3cc8abe2e55f8e066c5124e3772675aa236e1278'
$compiler = Join-Path $root 'compiler'
$params = '/CURRENTUSER /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOICONS /DIR="{0}"' -f $compiler
$process = Start-Process -FilePath (Join-Path $root 'compiler.exe') -ArgumentList $params -WindowStyle Hidden -Wait -PassThru
if ($process.ExitCode -ne 0 -or !(Test-Path -LiteralPath (Join-Path $compiler 'ISCC.exe'))) {
    throw "Inno Setup installation failed with exit code $($process.ExitCode)"
}
"ISCC=$compiler\ISCC.exe" >> $env:GITHUB_ENV
"ISLANG=$root\ChineseSimplified.isl" >> $env:GITHUB_ENV
