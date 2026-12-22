[CmdletBinding()]
param(
    [string]$QtRoot = (Join-Path $PSScriptRoot '..\local\Qt\6.8.3\msvc2022_64'),
    [switch]$Run,
    [switch]$SkipTests,
    [switch]$EngineOnly,
    [ValidatePattern('^FarmModsNative(?:-[a-zA-Z0-9-]+)?$')]
    [string]$OutputName = 'FarmModsNative'
)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$qt=(Resolve-Path -LiteralPath $QtRoot).Path
$out=Join-Path $root "local\$OutputName"
$data=Join-Path $out 'data'
$program=Join-Path $out 'FarmMods2.exe'
$oldPath=$env:PATH
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:PATH="$qt\bin;C:\Program Files (x86)\Windows Kits\10\bin\10.0.26100.0\x64;$env:PATH"
    foreach($dir in @($data,"$data\7zip","$data\SaveLink")){
        [void][IO.Directory]::CreateDirectory($dir)
    }
    foreach($file in 'catalog.json','relationships.json','guide.txt','zh-deltas.json','catalog_files.json.gz'){
        Copy-Item -LiteralPath "$root\resources\$file" -Destination $data
    }
    Copy-Item -LiteralPath "$PSScriptRoot\assets\presets.json" -Destination $data
    foreach($file in '7z.exe','7z.dll','License.txt','Copying.txt'){
        Copy-Item -LiteralPath "$root\resources\7zip\$file" -Destination "$data\7zip"
    }
    $dll="$root\src\SaveLink\FarmMods.SaveLink.dll"
    if(!(Test-Path -LiteralPath $dll)){
        dotnet build "$root\src\SaveLink" -c Release --ignore-failed-sources -m:1 -p:UseSharedCompilation=false -p:UseReferenceContracts=true
        if($LASTEXITCODE){throw 'SaveLink build failed.'}
        $dll="$root\src\SaveLink\bin\Release\net6.0\FarmMods.SaveLink.dll"
    }
    Copy-Item -LiteralPath $dll,"$root\src\SaveLink\manifest.json" -Destination "$data\SaveLink"
    Copy-Item -LiteralPath "$root\LICENSE" -Destination $out
    cmake --preset vs2026 "-DCMAKE_PREFIX_PATH=$qt" "-Dnative_dir:PATH=$out"
    if($LASTEXITCODE){ throw 'CMake configuration failed.' }
    if($EngineOnly){cmake --build --preset vs2026 --target sdv}
    else {cmake --build --preset vs2026}
    if($LASTEXITCODE){throw 'C++ build failed.'}
    $targets=@("$out\sdv.exe")
    if(!$EngineOnly){$targets+=$program}
    & "$qt\bin\windeployqt.exe" --release --no-compiler-runtime --no-translations --no-opengl-sw --no-ffmpeg --verbose 0 --qmldir "$PSScriptRoot\qml" @targets
    if($LASTEXITCODE){throw 'Qt deployment failed.'}
    if(Get-ChildItem -LiteralPath $out -File -Recurse | Where-Object {$_.Name -match '^python.*\.dll$|\.(py|pyc|pyd)$|^FarmModsEngine\.exe$'}){
        throw 'Unexpected legacy runtime in the native output.'
    }
    & "$out\sdv.exe" --guide "$out\index.html"
    if($LASTEXITCODE){throw 'Guide generation failed.'}
    if(!$SkipTests -and !$EngineOnly){
        ctest --preset vs2026
        if($LASTEXITCODE){throw 'Native tests failed.'}
    }
    Write-Output $out
    if($Run -and !$EngineOnly){Start-Process -FilePath $program -WorkingDirectory $out}
} finally { $env:PATH=$oldPath; Pop-Location }
