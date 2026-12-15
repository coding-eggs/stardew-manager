param(
    [ValidateSet('All', 'Plugin', 'Programs')][string]$Phase = 'All',
    [switch]$UseReferenceContracts,
    [string]$PrivatePack
)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$version = python -X utf8 scripts/windows_version.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
if ($Phase -ne 'Programs') {
    $contracts = $UseReferenceContracts.IsPresent.ToString().ToLowerInvariant()
    dotnet build .\src\SaveLink -c Release --ignore-failed-sources -m:1 -p:UseSharedCompilation=false "-p:Version=$version" "-p:InformationalVersion=$version" "-p:UseReferenceContracts=$contracts"
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    Copy-Item -LiteralPath '.\src\SaveLink\bin\Release\net6.0\FarmMods.SaveLink.dll' -Destination '.\src\SaveLink\' -Force
}
if ($Phase -eq 'Plugin') { return }
python -B -X utf8 src/archive_runtime.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
# The signed build replaces the DLL between these two phases. Never rebuild it here.
if (!(Test-Path -LiteralPath 'src/SaveLink/FarmMods.SaveLink.dll' -PathType Leaf)) { throw 'Build SaveLink first.' }
$env:PYTHONPATH=(Resolve-Path '.\local\build-deps').Path
$env:PYINSTALLER_CONFIG_DIR=(Join-Path $PSScriptRoot 'local/pyinstaller')
$dist = if ($PrivatePack) { '.\local\private' } else { '.\local\release' }
$options = @(
    '--noconfirm', '--log-level', 'WARN', '--onefile',
    '--manifest', 'resources/FarmMods.manifest',
    '--icon', 'resources/FarmMods.ico',
    '--specpath', '.', '--distpath', $dist, '--workpath', '.\local\build',
    '--add-data', 'src/SaveLink/manifest.json;SaveLink',
    '--add-data', 'src/SaveLink/FarmMods.SaveLink.dll;SaveLink'
)
foreach ($file in '7z.exe','7z.dll','License.txt','Copying.txt') {
    $options += '--add-data', "resources/7zip/$file;7zip"
}
foreach ($file in 'guide.txt','catalog.json','catalog_files.json.gz','relationships.json') {
    $options += '--add-data', "resources/$file;."
}
foreach ($module in 'numpy','torch','matplotlib','pandas','pytest','IPython','scipy','PIL','setuptools') {
    $options += '--exclude-module', $module
}
if (Test-Path -LiteralPath 'resources/zh-deltas.json' -PathType Leaf) {
    $options += '--add-data', 'resources/zh-deltas.json;.'
}
$cliOptions = $options
if ($PrivatePack) {
    python -B -X utf8 scripts/private_translations.py $PrivatePack
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    $options += '--add-data', 'local/build/private-zh.zip;.'
}
python -m PyInstaller @options --windowed --name FarmMods --version-file local/FarmMods.version --add-data 'resources/FarmMods.ico;.' src/desktop.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
if ($PrivatePack) { return }
python -m PyInstaller @cliOptions --console --name sdv --version-file local/sdv.version src/sdv.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& .\scripts\publish.ps1


