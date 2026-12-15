$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$env:PYTHONPATH = "$PSScriptRoot;$PWD\src;$PWD\local\build-deps"
$env:PYINSTALLER_CONFIG_DIR = Join-Path $PWD 'local\pyinstaller'
python -B -X utf8 src/archive_runtime.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
New-Item -ItemType Directory -Force -Path local\sync-tool | Out-Null
python -B -X utf8 -c "import windows_version as v; (v.ROOT / 'local/FarmMods-Sync.version').write_text(v.resource('FarmMods-Sync'), encoding='utf-8')"
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$options = @(
    '--noconfirm', '--onefile', '--console', '--log-level', 'WARN', '--name', 'FarmMods-Sync',
    '--paths','src','--icon','resources/FarmMods.ico','--version-file','local/FarmMods-Sync.version',
    '--specpath','.', '--distpath','local/sync-tool','--workpath','local/build'
)
foreach ($file in '7z.exe','7z.dll','License.txt','Copying.txt') {
    $options += '--add-data', "resources/7zip/$file;7zip"
}
foreach ($file in 'guide.txt','catalog.json','relationships.json','zh-deltas.json') {
    $options += '--add-data', "resources/$file;."
}
foreach ($module in 'numpy','torch','matplotlib','pandas','pytest','IPython','scipy','PIL','setuptools') {
    $options += '--exclude-module', $module
}
python -m PyInstaller @options scripts/sync_mods.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$exe = 'local\sync-tool\FarmMods-Sync.exe'
& $exe --list
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Copy-Item -LiteralPath docs\sync-mods.md -Destination local\sync-tool\README.md -Force
$notices = New-Item -ItemType Directory -Force -Path 'local/sync-tool/ThirdParty/7-Zip'
Copy-Item -LiteralPath 'resources/7zip/Copying.txt','resources/7zip/License.txt','resources/7zip/7z2606-src.tar.xz' -Destination $notices.FullName -Force
Compress-Archive -LiteralPath $exe,local\sync-tool\README.md,local\sync-tool\ThirdParty -DestinationPath local\FarmMods-Sync.zip -Force
Get-FileHash -LiteralPath $exe,local\FarmMods-Sync.zip -Algorithm SHA256
