param(
    [ValidateSet('All', 'Plugin', 'Programs')][string]$Phase = 'All',
    [switch]$UseReferenceContracts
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
# The signed build replaces the DLL between these two phases. Never rebuild it here.
if (!(Test-Path -LiteralPath 'src/SaveLink/FarmMods.SaveLink.dll' -PathType Leaf)) { throw 'Build SaveLink first.' }
$env:PYTHONPATH=(Resolve-Path '.\local\build-deps').Path
$env:PYINSTALLER_CONFIG_DIR=(Join-Path $PSScriptRoot 'local/pyinstaller')
$options = @(
    '--noconfirm', '--log-level', 'WARN', '--onefile',
    '--manifest', 'resources/FarmMods.manifest',
    '--specpath', '.', '--distpath', '.\local\release', '--workpath', '.\local\build',
    '--add-data', 'src/SaveLink/manifest.json;SaveLink',
    '--add-data', 'src/SaveLink/FarmMods.SaveLink.dll;SaveLink'
)
foreach ($file in 'guide.txt','catalog.json','catalog_files.json.gz','relationships.json') {
    $options += '--add-data', "resources/$file;."
}
foreach ($module in 'numpy','torch','matplotlib','pandas','pytest','IPython','scipy','PIL','setuptools') {
    $options += '--exclude-module', $module
}
python -m PyInstaller @options --windowed --name FarmMods --version-file local/FarmMods.version src/desktop.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
python -m PyInstaller @options --console --name sdv --version-file local/sdv.version src/sdv.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& .\scripts\publish.ps1


