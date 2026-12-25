# Runs Helios Core as a Windows service on a PC that also has the official Sunshine installed.
# It installs Sunshine and adds a service, so use it only on GitHub's temporary machines.
param([Parameter(Mandatory)] [string] $Core, [Parameter(Mandatory)] [string] $Installer)
$ErrorActionPreference = 'Stop'

$failures = @()
function Check([string] $name, [bool] $ok) {
    if ($ok) { Write-Host "PASS  $name" } else { Write-Host "FAIL  $name"; $script:failures += $name }
}
function Test-Answers([int] $seconds) {
    $end = (Get-Date).AddSeconds($seconds)
    do {
        try { Invoke-WebRequest 'http://127.0.0.1:47989/serverinfo' -TimeoutSec 5 | Out-Null; return $true } catch { Start-Sleep 1 }
    } while ((Get-Date) -lt $end)
    $false
}
# Which programs hold the port that Moonlight clients use. More than one is a fault.
function Get-Owner {
    $ids = (Get-NetTCPConnection -LocalPort 47989 -State Listen -ErrorAction SilentlyContinue).OwningProcess | Sort-Object -Unique
    ($ids | ForEach-Object { (Get-Process -Id $_).ProcessName }) -join ' and '
}
function Stop-AndWait([string] $name) {
    Stop-Service $name
    (Get-Service $name).WaitForStatus('Stopped', '00:00:40')
}

$install = Start-Process msiexec "/i `"$Installer`" /qn /norestart" -Wait -PassThru
Check "Official Sunshine installed (code $($install.ExitCode))" ($install.ExitCode -in 0, 3010)
if ((Get-Service SunshineService).Status -ne 'Running') { Start-Service SunshineService }
Check 'Official Sunshine answers' ((Test-Answers 90) -and (Get-Owner) -eq 'sunshine')
Stop-AndWait SunshineService
$sunshine = "$env:ProgramFiles\Sunshine"
function Get-Fingerprint { (Get-ChildItem $sunshine -Recurse -File | Get-FileHash | ForEach-Object { "$($_.Path) $($_.Hash)" }) -join "`n" }
$before = Get-Fingerprint

$folder = "$env:ProgramFiles\Helios\Core"
New-Item -ItemType Directory $folder | Out-Null
# The earlier tests leave a config folder behind. A fresh setup has none.
Copy-Item "$Core\*" $folder -Recurse -Exclude config
New-Item -ItemType Directory "$folder\config" | Out-Null
Copy-Item "$folder\helios.conf" "$folder\config\sunshine.conf"
New-Service HeliosCore -BinaryPathName "`"$folder\tools\HeliosCoreService.exe`"" -DisplayName 'Helios Core' -StartupType Manual | Out-Null

Start-Service HeliosCore
Check 'Helios Core answers when its service runs' ((Test-Answers 90) -and (Get-Owner) -eq 'HeliosCore')
$program = Get-CimInstance Win32_Process -Filter "Name='HeliosCore.exe'" | Select-Object -First 1
$account = if ($program) { (Invoke-CimMethod $program -MethodName GetOwner).User }
Check "It runs as SYSTEM, which the lock screen needs (it is '$account')" ($account -eq 'SYSTEM')
Check 'No official Sunshine is running' (-not (Get-Process sunshine -ErrorAction SilentlyContinue))
Check 'Its settings and pairing data are in its own folder' (Test-Path "$folder\config\credentials")
Check 'It has its own service log' (Test-Path "$env:windir\Temp\helioscore.log")
Stop-AndWait HeliosCore
Check 'Stopping the service stops Helios Core' (-not (Get-Process HeliosCore -ErrorAction SilentlyContinue))
Check "The installed Sunshine's files are unchanged" ((Get-Fingerprint) -eq $before)

Start-Service SunshineService
Check 'Official Sunshine still works afterwards' ((Test-Answers 90) -and (Get-Owner) -eq 'sunshine')
Start-Service HeliosCore
Start-Sleep 20
Check 'If both are started, the one already running keeps the port' ((Test-Answers 10) -and (Get-Owner) -eq 'sunshine')
Stop-AndWait HeliosCore
Stop-AndWait SunshineService
Start-Service HeliosCore
Check 'Helios Core starts again after that' ((Test-Answers 90) -and (Get-Owner) -eq 'HeliosCore')
Start-Service SunshineService
Start-Sleep 20
Check 'It also keeps the port when Sunshine is started second' ((Test-Answers 10) -and (Get-Owner) -eq 'HeliosCore')

Get-Content "$env:windir\Temp\helioscore.log" -Tail 25 -ErrorAction SilentlyContinue
if ($failures) { throw "$($failures.Count) check(s) failed: $($failures -join '; ')" }
