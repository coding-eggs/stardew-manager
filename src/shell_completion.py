"""PowerShell native completion, generated once per shell without a process per Tab."""
import argparse
import base64
import json

from manager import ALIASES
from presets import PRESETS


def powershell(parser, m):
    commands = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    options = {name: [flag for action in cmd._actions if action.help != argparse.SUPPRESS
                      for flag in action.option_strings]
               for name, cmd in commands.choices.items()}
    mods = [dict(key=key, label=f'{m.lib.info[key][0]} · {e["name"]}',
                 aliases=[a for a, k in ALIASES.items() if k == key])
            for key, e in m.lib.items.items() if key in m.lib.info]
    data = dict(options=options, profiles=str(m.folder), mods=mods,
                presets=[s for p in PRESETS for s in (p.key, p.name)])
    # Never interpolate catalog text or paths as PowerShell source. ASCII output
    # also avoids the legacy Windows PowerShell native pipeline code page.
    payload = base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()
    return SCRIPT.replace('PAYLOAD', payload)


SCRIPT = r"""
Register-ArgumentCompleter -Native -CommandName sdv,sdv.exe,sdv.cmd -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)
    $data = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('PAYLOAD')) | ConvertFrom-Json
    $before = @($commandAst.CommandElements | Where-Object {
        $_.Extent.EndOffset -le ($cursorPosition - $wordToComplete.Length)
    } | ForEach-Object { $_.Extent.Text })
    $prefix = $wordToComplete.Trim("'", '"')
    $cmd = if ($before.Count -ge 2) { $before[1] }
    $last = $before[-1]
    function Write-SdvCandidate([string]$value, [string]$label = $value) {
        if (!$value) { return }
        $insert = if ($value -match '^[\w.-]+$') { $value } else { "'" + $value.Replace("'", "''") + "'" }
        [System.Management.Automation.CompletionResult]::new($insert,$label,'ParameterValue',$label)
    }
    if ($before.Count -lt 2) {
        $choices = @($data.options.PSObject.Properties.Name) + @('--help','--version')
    } elseif ($last -in @('-p','--profile','--clone') -or ($cmd -eq 'use' -and $before.Count -eq 2)) {
        $choices = @(Get-ChildItem -LiteralPath $data.profiles -Directory -ErrorAction SilentlyContinue |
            Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'state.json') } |
            ForEach-Object { $_.Name })
    } elseif ($last -eq '--preset' -or ($cmd -eq 'presets' -and !$prefix.StartsWith('-'))) {
        $choices = $data.presets
    } elseif ($last -in @('--archive','--downloads','--timeout','--file-id','--base','--create')) {
        return
    } elseif ($cmd -eq 'repository' -and $before.Count -eq 2 -and !$prefix.StartsWith('-')) {
        $choices = @('show','refresh','verify')
    } elseif ($cmd -eq 'nexus' -and $before.Count -eq 2 -and !$prefix.StartsWith('-')) {
        $choices = @('status','verify','set','clear')
    } elseif ($cmd -eq 'completion' -and $before.Count -eq 2 -and !$prefix.StartsWith('-')) {
        $choices = @('powershell')
    } else {
        if (!$prefix.StartsWith('-') -and $cmd -in @('install','reinstall','plan','remove','fetch','export','search','add')) {
            foreach ($mod in $data.mods) {
                if ($before -contains $mod.key) { continue }
                foreach ($aliasName in $mod.aliases) {
                    if ($prefix -and $cmd -ne 'add' -and $aliasName.StartsWith($prefix,'OrdinalIgnoreCase')) {
                        Write-SdvCandidate $aliasName "$aliasName  $($mod.label)"
                    }
                }
                if ($cmd -eq 'add' -and $mod.key.StartsWith('f')) { continue }
                if ($mod.key.StartsWith($prefix,'OrdinalIgnoreCase') -or $mod.label.IndexOf($prefix,[StringComparison]::OrdinalIgnoreCase) -ge 0) {
                    Write-SdvCandidate $mod.key "$($mod.key)  $($mod.label)"
                }
            }
            if ($prefix) { return }
        }
        $choices = $data.options.$cmd
        foreach ($set in @(@('-p','--profile','--default','--vanilla'),@('--zh','--no-zh'),@('--all','--installed','--missing'),@('--install','--uninstall'))) {
            if ($before | Where-Object { $_ -in $set }) {
                $choices = @($choices | Where-Object { $_ -notin $set })
            }
        }
        if ($before -contains '--default' -or $before -contains '--vanilla') {
            $choices = @($choices | Where-Object { $_ -notin @('--allow-missing','--all','--missing') })
        }
        if ($before | Where-Object { $_ -in @('--allow-missing','--all','--missing') }) {
            $choices = @($choices | Where-Object { $_ -notin @('--default','--vanilla') })
        }
    }
    foreach ($item in $choices) {
        if ($item.StartsWith($prefix,'OrdinalIgnoreCase') -and $item -notin $before) {
            Write-SdvCandidate $item
        }
    }
}
""".strip()
