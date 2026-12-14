$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
dotnet build .\src\SaveLink -c Release --ignore-failed-sources
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Copy-Item -LiteralPath '.\src\SaveLink\bin\Release\net6.0\FarmMods.SaveLink.dll' -Destination '.\src\SaveLink\' -Force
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
python -m PyInstaller @options --windowed --name FarmMods src/desktop.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
python -m PyInstaller @options --console --name sdv src/sdv.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& .\scripts\publish.ps1


