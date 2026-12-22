[CmdletBinding()]
param(
    [ValidatePattern('^FarmModsNative-[a-zA-Z0-9-]+$')]
    [string]$OutputName = 'FarmModsNative-Release200',
    [string]$Crt = 'C:\Program Files\Microsoft Visual Studio\18\Enterprise\VC\Redist\MSVC\14.52.37025\x64\Microsoft.VC145.CRT',
    [string]$Inno = (Join-Path $PSScriptRoot '..\local\inno-6.7.4'),
    [switch]$TestInstaller
)
$ErrorActionPreference = 'Stop'
$version = '2.0.0'
$repo = (Resolve-Path -LiteralPath "$PSScriptRoot\..").Path
$local = "$repo\local"
$build = "$local\$OutputName"
$id = [guid]::NewGuid().ToString('N').Substring(0,12)
$stage = "$local\pack-$version-$id"
$release = "$stage\release"
$installed = "$stage\installed"
$portable = "$stage\portable\FarmMods"
$iscc = "$Inno\tools\{app}\ISCC.exe"
$archives = "$local\qt-6.8.3-redistribution"
$hashes = @{
    qtbase = '56001b905601bb9023d399f3ba780d7fa940f3e4861e496a7c490331f49e0b80'
    qtdeclarative = '1f03a2b8f5588b4face7da87926e9b2c1372b3a32157c52df07a75067a9db1af'
    qtsvg = '35eb516460f00f264eb504baa253432384351cf23fb9980a5857190e8deef438'
}
foreach ($exe in 'FarmMods2.exe','sdv.exe') {
    if ((Get-Item -LiteralPath "$build\$exe").VersionInfo.ProductVersion -ne $version) { throw "Wrong version of $exe" }
}
foreach ($file in Get-ChildItem -LiteralPath $build -Recurse -Force) {
    if (($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        (!$file.PSIsContainer -and $file.Name -notmatch '^(qmldir|LICENSE|.*\.(dll|exe|json|gz|html|png|qml|qmltypes|txt))$')) {
        throw "Unexpected build file $file"
    }
}
foreach ($dir in $release,"$installed\bin","$portable\ThirdParty\7-Zip","$portable\ThirdParty\Qt6","$stage\sources") {
    [void][IO.Directory]::CreateDirectory($dir)
}
Write-Host "Staging in $stage"
foreach ($module in $hashes.Keys) {
    $archive = "$archives\$module-everywhere-src-6.8.3.tar.xz"
    if ((Get-FileHash -LiteralPath $archive).Hash -ne $hashes[$module]) { throw "Invalid source $archive" }
    Copy-Item -LiteralPath $archive -Destination "$stage\sources"
    & tar.exe -xf $archive -C "$portable\ThirdParty\Qt6" --include '*/LICENSE*' --include '*/src/*/qt_attribution.json'
    if ($LASTEXITCODE) { throw "Cannot extract licenses for $module" }
}
Copy-Item -LiteralPath "$repo\resources\7zip\7z2606-src.tar.xz" -Destination "$stage\sources"
Copy-Item -LiteralPath "$PSScriptRoot\THIRD_PARTY.md" -Destination $portable
Copy-Item -Path "$build\data\7zip\*.txt" -Destination "$portable\ThirdParty\7-Zip"
Copy-Item -LiteralPath "$build\FarmMods2.exe" -Destination "$portable\FarmMods.exe"
Copy-Item -Path "$Crt\*.dll","$build\Qt6*.dll" -Destination $portable
foreach ($item in 'LICENSE','index.html','D3Dcompiler_47.dll','dxcompiler.dll','dxil.dll','generic','iconengines','imageformats','networkinformation','platforms','qml','tls') {
    Copy-Item -LiteralPath "$build\$item" -Destination $portable -Recurse
}
Copy-Item -Path "$portable\*" -Destination $installed -Recurse
Copy-Item -Path "$Crt\*.dll" -Destination "$installed\bin"
foreach ($item in 'Qt6Core.dll','Qt6Network.dll','networkinformation','tls') {
    Copy-Item -LiteralPath "$build\$item" -Destination "$installed\bin" -Recurse
}
foreach ($dst in $portable,"$installed\bin") {
    Copy-Item -LiteralPath "$build\sdv.exe" -Destination $dst
    foreach ($item in 'catalog.json','catalog_files.json.gz','guide.txt','presets.json','relationships.json','zh-deltas.json',
                      '7zip\7z.exe','7zip\7z.dll','7zip\License.txt','7zip\Copying.txt','SaveLink\manifest.json','SaveLink\FarmMods.SaveLink.dll') {
        $dest = "$dst\data\$item"
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($dest))
        Copy-Item -LiteralPath "$build\data\$item" -Destination $dest
    }
}
[IO.File]::WriteAllText("$installed\farmmods.install",$version)
[IO.File]::WriteAllText("$portable\farmmods.portable",$version)
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory("$stage\portable","$release\FarmMods-Portable.zip")
[IO.Compression.ZipFile]::CreateFromDirectory("$stage\sources","$release\FarmMods-ThirdParty-Sources.zip",[IO.Compression.CompressionLevel]::NoCompression,$false)
$common = @('/Q',"/DAppVersion=$version","/DStageDir=$installed","/DChineseMessages=$Inno\ChineseSimplified.isl")
& $iscc @common "/O$release" "$repo\scripts\FarmMods.iss"
if ($LASTEXITCODE) { throw 'Inno Setup failed' }
foreach ($file in Get-ChildItem -LiteralPath $release -File) {
    $sha = (Get-FileHash -LiteralPath $file.FullName).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText("$($file.FullName).sha256","$sha  $($file.Name)" + [Environment]::NewLine,[Text.Encoding]::ASCII)
}
if ($TestInstaller) {
    $testRoot = "$local\test-install-$id"
    & $iscc @common "/DTestRoot=$testRoot" "$repo\scripts\FarmMods.iss"
    if ($LASTEXITCODE) { throw 'Test installer build failed' }
    & "$repo\scripts\test_installer.ps1" -TestRoot $testRoot
}
Write-Host "Release files in $release"
