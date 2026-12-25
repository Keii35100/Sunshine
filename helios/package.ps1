# Collects a finished build into the folder that Helios carries. Only what Helios Core needs to run.
param(
    [Parameter(Mandatory)] [string] $Built,
    [Parameter(Mandatory)] [string] $Out,
    [Parameter(Mandatory)] [string] $Version,
    [Parameter(Mandatory)] [string] $Source
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot

New-Item -ItemType Directory "$Out/tools" | Out-Null
Copy-Item "$Built/HeliosCore.exe", "$Built/*.dll" $Out
Copy-Item "$Built/tools/HeliosCoreService.exe" "$Out/tools"
Copy-Item "$Built/assets" $Out -Recurse
if (Test-Path "$Out/assets/web") { Remove-Item "$Out/assets/web" -Recurse }
Copy-Item "$root/LICENSE", "$root/NOTICE", "$PSScriptRoot/helios.conf" $Out
Set-Content "$Out/version.txt" $Version
Set-Content "$Out/ABOUT.txt" (@(Get-Content "$PSScriptRoot/ABOUT.txt") + $Source)
Get-ChildItem $Out -Recurse -File | ForEach-Object { '{0,8:N2} MB  {1}' -f ($_.Length / 1MB), [IO.Path]::GetRelativePath((Resolve-Path $Out), $_.FullName) }
