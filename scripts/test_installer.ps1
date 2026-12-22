[CmdletBinding()]
param([Parameter(Mandatory)][string]$TestRoot)

# Run only /DTestRoot builds, never the production installer. All changes to
# startup, file associations and PATH use the redirected registry branch.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Assert-InstallerTest([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw "Installer test failed. $Message" }
}

function Assert-PlainTestItem([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    Assert-InstallerTest (-not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) "Unexpected link. $Path"
}

$local = Join-Path (Split-Path -Parent $PSScriptRoot) 'local'
$id = Split-Path -Leaf $TestRoot
Assert-InstallerTest ($id -cmatch '^test-install-[a-zA-Z0-9-]{8,64}$') 'Expected a random test-install-<id> name.'
Assert-InstallerTest ($TestRoot -ieq (Join-Path $local $id)) 'Use an absolute path directly below the project local directory.'
$setup = Join-Path $TestRoot 'FarmMods-Setup-Test.exe'
foreach ($path in $local, $TestRoot, $setup) { Assert-PlainTestItem $path }
Assert-InstallerTest (@(Get-ChildItem -LiteralPath $TestRoot -Force).Count -eq 1) 'Use a freshly built test directory.'
$info = [Diagnostics.FileVersionInfo]::GetVersionInfo($setup)
Assert-InstallerTest ($info.FileDescription.TrimEnd() -ceq "FarmMods ISOLATED TEST $id") 'Expected an isolated build for this exact test directory.'
$version = "$($info.FileMajorPart).$($info.FileMinorPart).$($info.FileBuildPart)"

$app = Join-Path $TestRoot 'Program Files\FarmMods'
$bin = Join-Path $app 'bin'
$uninstall = Join-Path $app 'unins000.exe'
$exe = Join-Path $app 'FarmMods.exe'
$linkPaths = @((Join-Path $TestRoot 'Desktop\FarmMods.lnk'), (Join-Path $TestRoot 'Programs\FarmMods.lnk'))
$portable = Join-Path $TestRoot 'Portable App'
$dataDir = Join-Path $TestRoot 'Data'
$legacyProfile = Join-Path $TestRoot 'Documents\WindowsPowerShell\profile.ps1'
$modernProfile = Join-Path $TestRoot 'Documents\PowerShell\profile.ps1'
$completionFile = Join-Path $app 'resources\sdv-completion.ps1'
$testKey = "Software\FarmModsTest\$id"
$runKey = 'Software\Microsoft\Windows\CurrentVersion\Run'
$extKey = 'Software\Classes\.fmpack'
$commandKey = 'Software\Classes\FarmMods.ResourcePack\shell\open\command'
$hive = [Microsoft.Win32.RegistryKey]::OpenBaseKey('CurrentUser','Registry64')
Assert-InstallerTest ($null -eq $hive.OpenSubKey($testKey)) 'The test registry key already exists.'
$owner = [guid]::NewGuid().ToString('N')
$key = $hive.CreateSubKey($testKey)
$key.SetValue('TestOwner', $owner)
$before = @{}
foreach ($name in 'Path','SDV_HOME','SDV_ARCHIVE','SDV_GAME','SDV_CREDENTIALS','PYTHONIOENCODING') {
    $before[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

function Get-TestValue([string]$SubKey, [string]$Name = '') {
    $sub = $key.OpenSubKey($SubKey)
    if ($null -eq $sub) { return $null }
    try { return $sub.GetValue($Name, $null, 'DoNotExpandEnvironmentNames') }
    finally { $sub.Dispose() }
}

function Set-TestValue([string]$SubKey, [string]$Name, [string]$Value, [string]$Kind = 'String') {
    $sub = $key.CreateSubKey($SubKey)
    try { $sub.SetValue($Name, $Value, $Kind) }
    finally { $sub.Dispose() }
}

function Assert-TestPath([string]$Expected, [string]$Kind) {
    $sub = $key.OpenSubKey('Environment')
    try {
        Assert-InstallerTest ($sub.GetValueKind('Path') -eq $Kind) 'Path registry type changed.'
        Assert-InstallerTest ($sub.GetValue('Path', $null, 'DoNotExpandEnvironmentNames') -ceq $Expected) 'Unexpected PATH content.'
    } finally { $sub.Dispose() }
}

function Invoke-TestSetup([string]$Step, [string]$Options = '', [switch]$Remove) {
    $program = $setup
    $log = Join-Path $TestRoot "$Step.log"
    if ($Remove) {
        Assert-PlainTestItem $app
        Assert-PlainTestItem $uninstall
        $program = $uninstall
    } else {
        $Options = ('/DIR="{0}" {1}' -f $app, $Options)
    }
    $parameters = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="{0}" {1}' -f $log, $Options
    $proc = Start-Process -FilePath $program -ArgumentList $parameters -WorkingDirectory $TestRoot -WindowStyle Hidden -Wait -PassThru
    Assert-InstallerTest ($proc.ExitCode -eq 0) "$Step returned $($proc.ExitCode). Check $log"
    Write-Output "$Step passed"
}

try {
    $env:SDV_HOME = $dataDir
    $env:SDV_GAME = Join-Path $TestRoot 'NoGame'
    $env:SDV_ARCHIVE = Join-Path $TestRoot 'NoArchive'
    $env:SDV_CREDENTIALS = Join-Path $TestRoot 'NoCredentials'
    $env:PYTHONIOENCODING = 'utf-8'
    $oldFile = Join-Path $portable 'local\backups\example.txt'
    $migrated = Join-Path $dataDir 'backups\example.txt'
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $oldFile))
    [IO.File]::WriteAllText($oldFile, $owner)

    $original = '%SystemRoot%\System32;' + $bin + '-other'
    Set-TestValue 'Environment' 'Path' $original 'ExpandString'
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $legacyProfile))
    [IO.File]::WriteAllText($legacyProfile, '# ' + $owner, [Text.Encoding]::Unicode)
    $originalProfile = [Convert]::ToBase64String([IO.File]::ReadAllBytes($legacyProfile))
    Invoke-TestSetup 'install' ('/MERGETASKS="autostart,importportable" /PORTABLE="{0}"' -f $portable)
    Assert-InstallerTest (Test-Path -LiteralPath $completionFile) 'Completion was not installed by default.'
    foreach ($profilePath in $legacyProfile, $modernProfile) {
        Assert-InstallerTest ([IO.File]::ReadAllText($profilePath).Contains('>>> FarmMods sdv')) 'Missing startup hook.'
    }
    $newHook = [IO.File]::ReadAllText($modernProfile)
    Assert-TestPath "$original;$bin" 'ExpandString'
    $shell = New-Object -ComObject WScript.Shell
    foreach ($path in $linkPaths) {
        Assert-InstallerTest (Test-Path -LiteralPath $path -PathType Leaf) "Missing $path"
        $link = $shell.CreateShortcut($path)
        Assert-InstallerTest ($link.TargetPath -ieq $exe) "Wrong shortcut target in $path"
        Assert-InstallerTest ($link.IconLocation -imatch ('^"?' + [Regex]::Escape($exe) + '"?,\s*0$')) "Wrong icon location in $path"
    }
    Assert-InstallerTest ((Get-TestValue 'Software\Classes\FarmMods.ResourcePack\DefaultIcon') -ieq ('"{0}",0' -f $exe)) 'Wrong resource pack icon.'
    Assert-InstallerTest ((Get-TestValue $runKey 'FarmMods') -ceq ('"{0}"' -f $exe)) 'Unexpected startup command.'
    Assert-InstallerTest ((Get-TestValue $extKey) -ceq 'FarmMods.ResourcePack') 'Missing file association.'
    Assert-InstallerTest ((Get-TestValue $commandKey) -ceq ('"{0}" "%1"' -f $exe)) 'Wrong pack command.'
    Assert-InstallerTest ([IO.File]::ReadAllText($migrated) -ceq $owner) 'Portable import did not copy backup.'
    Assert-InstallerTest ([IO.File]::ReadAllText($oldFile) -ceq $owner) 'Portable data changed.'

    # Simulate a newly opened terminal using the redirected registry in this process.
    Push-Location -LiteralPath $TestRoot
    try {
        $env:Path = [Environment]::ExpandEnvironmentVariables((Get-TestValue 'Environment' 'Path'))
        $cli = Get-Command sdv
        Assert-InstallerTest (($cli.CommandType -eq 'Application') -and ($cli.Source -ieq (Join-Path $bin 'sdv.exe'))) 'sdv is not resolvable via the installed PATH.'
        $result = & sdv --version
        Assert-InstallerTest (($LASTEXITCODE -eq 0) -and ($result -eq "FarmMods $version")) 'Unexpected sdv version.'
        $result = & sdv doctor
        Assert-InstallerTest (($LASTEXITCODE -eq 0) -and (($result -join ' ').Contains($dataDir))) 'sdv doctor failed or used another home.'
        if ($info.FileMajorPart -ge 2) {
            $runtime = Join-Path $bin 'data\7zip'
            Assert-InstallerTest ((Get-FileHash -LiteralPath "$runtime\7z.dll").Hash -eq '500DB9EB17F3C21B729BA41DD02ECFE1823DA05028C7E4BA129084CC74CC364E') 'Unexpected 7z.dll.'
            Assert-InstallerTest ((Get-FileHash -LiteralPath "$runtime\7z.exe").Hash -eq 'DC0493429FE28136FCB177A0E77C9875CBB3B0BFF5F2F8EEBA4DF302E98CEF76') 'Unexpected 7z.exe.'
        } else {
            Assert-InstallerTest (($result -join ' ') -match '7-Zip .*RAR5') 'Missing embedded archive runtime.'
        }
        Assert-InstallerTest (Test-Path -LiteralPath (Join-Path $app 'ThirdParty\7-Zip\License.txt')) 'Missing 7-Zip notices.'
    } finally {
        $env:Path = $before['Path']
        Pop-Location
    }
    [IO.File]::AppendAllText($completionFile, '# stale')
    Invoke-TestSetup 'upgrade'
    Assert-InstallerTest ([IO.File]::ReadAllText($modernProfile) -ceq $newHook) 'Upgrade duplicated completion.'
    Assert-InstallerTest (-not [IO.File]::ReadAllText($completionFile).Contains('# stale')) 'Upgrade did not refresh completion.'
    Assert-TestPath "$original;$bin" 'ExpandString'
    Assert-InstallerTest ((Get-TestValue $runKey 'FarmMods') -ceq ('"{0}"' -f $exe)) 'Upgrade lost startup preference.'
    Assert-InstallerTest ([IO.File]::ReadAllText($migrated) -ceq $owner) 'Upgrade changed imported data.'
    # The in-app path should preserve preferences even when Inno has no
    # previous-task registry in this isolated build.
    $marker = Join-Path $app 'farmmods.install'
    [IO.File]::WriteAllText($marker, '1.0.0')
    Invoke-TestSetup 'app-update' '/FARMMODSUPDATE=1.0.0 /NOCLOSEAPPLICATIONS'
    Assert-InstallerTest ([IO.File]::ReadAllText($marker).Trim() -ceq $version) 'App update did not install the new version.'
    Assert-TestPath "$original;$bin" 'ExpandString'
    Assert-InstallerTest ([IO.File]::ReadAllText($modernProfile) -ceq $newHook) 'App update changed completion.'
    Assert-InstallerTest ((Get-TestValue $runKey 'FarmMods') -ceq ('"{0}"' -f $exe)) 'App update changed startup.'
    Assert-InstallerTest ([IO.File]::ReadAllText($migrated) -ceq $owner) 'App update changed user data.'
    Set-TestValue 'Environment' 'Path' "$original;$bin;AfterInstall" 'ExpandString'
    Invoke-TestSetup 'uninstall' -Remove
    Assert-InstallerTest ([Convert]::ToBase64String([IO.File]::ReadAllBytes($legacyProfile)) -ceq $originalProfile) 'Uninstall changed the original profile.'
    Assert-InstallerTest (-not (Test-Path -LiteralPath $modernProfile)) 'Uninstall left the generated profile.'
    Assert-InstallerTest (-not (Test-Path -LiteralPath $completionFile)) 'Uninstall left the completion script.'
    Assert-TestPath "$original;AfterInstall" 'ExpandString'
    foreach ($path in ($linkPaths + @($exe,(Join-Path $bin 'sdv.exe')))) {
        Assert-InstallerTest (-not (Test-Path -LiteralPath $path)) "Unexpected leftover $path"
    }
    Assert-InstallerTest ($null -eq (Get-TestValue $runKey 'FarmMods')) 'Startup command remained.'
    Assert-InstallerTest ($null -eq (Get-TestValue $extKey)) 'Default association remained.'
    Assert-InstallerTest ($null -eq (Get-TestValue $commandKey)) 'Pack command remained.'
    Assert-InstallerTest ($null -eq (Get-TestValue 'Software\Classes\FarmMods.ResourcePack\DefaultIcon')) 'Pack icon remained.'
    Assert-InstallerTest ([IO.File]::ReadAllText($migrated) -ceq $owner) 'Uninstall deleted user data.'

    # Existing entries and their registry types must survive install and uninstall.
    $existing = $bin.ToUpperInvariant() + '\;Other'
    Set-TestValue 'Environment' 'Path' $existing
    Set-TestValue $extKey '' 'Other.Pack'
    Set-TestValue $runKey 'FarmMods' 'Other.exe'
    Invoke-TestSetup 'existing' '/NOICONS /TASKS="desktopicon,startmenu,addpath,fileassoc,autostart"'
    Assert-InstallerTest (-not (Test-Path -LiteralPath $modernProfile)) 'Ignored completion opt-out.'
    Assert-TestPath $existing 'String'
    foreach ($path in $linkPaths) { Assert-InstallerTest (-not (Test-Path -LiteralPath $path)) 'Ignored /NOICONS.' }
    Assert-InstallerTest ((Get-TestValue $extKey) -ceq 'Other.Pack') 'Replaced a different default.'
    Assert-InstallerTest ((Get-TestValue $runKey 'FarmMods') -ceq 'Other.exe') 'Replaced a different startup command.'
    Invoke-TestSetup 'app-update-existing' "/FARMMODSUPDATE=$version /NOCLOSEAPPLICATIONS"
    foreach ($path in $linkPaths) { Assert-InstallerTest (-not (Test-Path -LiteralPath $path)) 'App update added icons.' }
    Assert-InstallerTest (-not (Test-Path -LiteralPath $modernProfile)) 'App update enabled completion.'
    Assert-TestPath $existing 'String'
    Invoke-TestSetup 'existing-uninstall' -Remove
    Assert-TestPath $existing 'String'
    Assert-InstallerTest ((Get-TestValue $extKey) -ceq 'Other.Pack') 'Removed a different default.'
    Assert-InstallerTest ((Get-TestValue $runKey 'FarmMods') -ceq 'Other.exe') 'Removed a different startup command.'
    Write-Output 'Verified portable import, upgrade, CLI, shortcuts, PATH, file associations, startup and uninstall.'
} finally {
    foreach ($name in $before.Keys) { [Environment]::SetEnvironmentVariable($name, $before[$name], 'Process') }
    $key.Dispose()
    $check = $hive.OpenSubKey($testKey)
    if ($null -ne $check) {
        $ownKey = $check.GetValue('TestOwner') -ceq $owner
        $check.Dispose()
        if ($ownKey) { $hive.DeleteSubKeyTree($testKey) }
    }
    $hive.Dispose()
}
