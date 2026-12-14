$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
dotnet build .\SaveLink -c Release --ignore-failed-sources
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Copy-Item -LiteralPath '.\SaveLink\bin\Release\net6.0\FarmMods.SaveLink.dll' -Destination '.\SaveLink\' -Force
$env:PYTHONPATH=(Resolve-Path '.\local\build-deps').Path
$env:PYINSTALLER_CONFIG_DIR=(Join-Path $PSScriptRoot 'local/pyinstaller')
python -m PyInstaller --noconfirm --log-level WARN --windowed --onefile --manifest FarmMods.manifest --name FarmMods --specpath . --distpath .\local\release --workpath .\local\build --add-data 'SaveLink/manifest.json;SaveLink' --add-data 'SaveLink/FarmMods.SaveLink.dll;SaveLink' --add-data 'guide.txt;.' --add-data 'catalog.json;.' --add-data 'catalog_files.json.gz;.' --add-data 'relationships.json;.' --exclude-module numpy --exclude-module torch --exclude-module matplotlib --exclude-module pandas --exclude-module pytest --exclude-module IPython --exclude-module scipy --exclude-module PIL --exclude-module setuptools desktop.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& .\publish.ps1


