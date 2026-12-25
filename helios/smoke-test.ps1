# Starts a built Sunshine or Helios Core and checks that it runs with the expected settings.
# Meant for GitHub's temporary machines. It doesn't install anything.
param(
    [Parameter(Mandatory)] [string] $AppDir,
    [string] $Config = '',
    [switch] $Helios
)
$ErrorActionPreference = 'Stop'

$work = Join-Path ([IO.Path]::GetTempPath()) ("helios-smoke-" + [guid]::NewGuid())
New-Item -ItemType Directory $work | Out-Null
$conf = Join-Path $work 'test.conf'
if ($Config) { Copy-Item $Config $conf } else { New-Item -ItemType File $conf | Out-Null }
$log = Join-Path $work 'core.log'
$out = Join-Path $work 'out.txt'

$failures = @()
function Check([string] $name, [bool] $ok) {
    if ($ok) { Write-Host "PASS  $name" } else { Write-Host "FAIL  $name"; $script:failures += $name }
}
function Get-Status([string] $url, [string] $login = '') {
    $basic = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes($login))
    $headers = if ($login) { @{ Authorization = "Basic $basic" } } else { @{} }
    (Invoke-WebRequest $url -Headers $headers -SkipCertificateCheck -SkipHttpErrorCheck -MaximumRedirection 0 -TimeoutSec 10 -ErrorAction SilentlyContinue).StatusCode
}

$exe = Join-Path $AppDir 'sunshine.exe'
# A throwaway login, made the way Helios can make one: without any web page.
$login = 'helios-test:' + [guid]::NewGuid().ToString('N')
$user, $password = $login -split ':'
Start-Process $exe -ArgumentList "`"$conf`"", '--creds', $user, $password -WorkingDirectory $AppDir -Wait -NoNewWindow

$process = Start-Process $exe -ArgumentList "`"$conf`"", "`"log_path=$log`"" -WorkingDirectory $AppDir `
    -RedirectStandardOutput $out -RedirectStandardError (Join-Path $work 'err.txt') -PassThru
try {
    $info = $null
    foreach ($attempt in 1..60) {
        if ($process.HasExited) { break }
        try { $info = (Invoke-WebRequest 'http://127.0.0.1:47989/serverinfo' -TimeoutSec 5).Content; break } catch { Start-Sleep 2 }
    }
    Check 'Moonlight clients can find it (serverinfo answers)' ($info -match '<hostname>')

    $api = 0
    foreach ($attempt in 1..10) {
        try { $api = Get-Status 'https://127.0.0.1:47990/api/config' $login } catch { $api = 0 }
        if ($api) { break }
        Start-Sleep 2
    }
    Check "Settings API works from this PC (status $api)" ($api -eq 200)
    $pin = Get-Status 'https://127.0.0.1:47990/api/pin' $login
    Check "Pairing API works from this PC (status $pin)" ($pin -eq 200)
    $anonymous = Get-Status 'https://127.0.0.1:47990/api/config'
    Check "The API asks for a login (status $anonymous)" ($anonymous -eq 401)
    $page = Get-Status 'https://127.0.0.1:47990/' $login
    $pageExpected = if ($Helios) { 404 } else { 200 }
    Check "Web page answers $pageExpected (status $page)" ($page -eq $pageExpected)

    $address = (Get-NetIPConfiguration | Where-Object IPv4DefaultGateway | Select-Object -First 1).IPv4Address.IPAddress
    $network = Get-Status "https://${address}:47990/api/config" $login
    $text = (Get-Content $log, $out -ErrorAction SilentlyContinue) -join "`n"

    if ($Helios) {
        Check "The network address is refused (status $network)" ($network -eq 403)
        foreach ($line in Get-Content $Config | Where-Object { $_ -match '^\s*\w+\s*=' }) {
            $name, $value = $line -split '=', 2 | ForEach-Object Trim
            Check "Setting loaded: $name = $value" ($text -match "config: '$name' = $value")
        }
        Check 'No setting was unknown to Sunshine' ($text -notmatch 'Unrecognized configurable option')
        Check 'No tray icon' ($text -notmatch 'Starting system tray')
    }

    Start-Sleep 5
    $process.Refresh()
    Check 'Still running' (-not $process.HasExited)
    if (-not $process.HasExited) {
        Write-Host ("Idle memory: {0:N1} MB" -f ($process.PrivateMemorySize64 / 1MB))
    }
    Write-Host ("sunshine.exe: {0:N1} MB" -f ((Get-Item $exe).Length / 1MB))
    $total = (Get-ChildItem $AppDir -Recurse -File | Measure-Object Length -Sum).Sum
    Write-Host ("Whole folder: {0:N1} MB" -f ($total / 1MB))
}
finally {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }
    Write-Host '--- log ---'
    Get-Content $log, $out -ErrorAction SilentlyContinue | Select-Object -First 200
}
if ($failures) { throw "$($failures.Count) check(s) failed: $($failures -join '; ')" }
