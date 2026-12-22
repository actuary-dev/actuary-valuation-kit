# Runs the whole life of a package as a new user would: install, start, demonstration book,
# check, run, upgrade, go back, remove. The profile folders are inside -WorkRoot and the
# tools of the computer (Python, uv, git) are out of reach, so nothing outside -WorkRoot is
# read or written. clean-machine.wsb does the same inside Windows Sandbox, on a machine that
# never had them.
param(
    [Parameter(Mandatory = $true)][string]$Package,
    [string]$WorkRoot = (Join-Path ([IO.Path]::GetTempPath()) "avk-clean-$PID"),
    [string]$ResultFolder,
    [int]$Policies = 200,
    [int]$RunLimit = 900
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$steps = New-Object System.Collections.ArrayList
$clock = [Diagnostics.Stopwatch]::StartNew()
$studio = $null

function Step([string]$Name, [scriptblock]$Work) {
    $begun = $clock.Elapsed.TotalSeconds
    $problem = ''
    try { & $Work } catch { $problem = $_.Exception.Message }
    $seconds = [Math]::Round($clock.Elapsed.TotalSeconds - $begun, 1)
    [void]$steps.Add([ordered]@{ step = $Name; ok = ($problem -eq ''); seconds = $seconds; problem = $problem })
    Write-Host ('{0,7:N1} s  {1}  {2}' -f $seconds, $(if ($problem) { 'FAILED' } else { 'ok    ' }), $Name)
    if ($problem) { throw "${Name}: $problem" }
}

function Expect($Condition, [string]$Text) { if (-not $Condition) { throw $Text } }

function Invoke-Script([string]$Path, [string[]]$Arguments) {
    $output = & $powershell -NoProfile -ExecutionPolicy Bypass -File $Path @Arguments 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) { throw $output.Trim() }
    $output
}

function Read-Answer($Response) {
    # Windows PowerShell 5.1 reads JSON without a stated character set as Latin-1.
    $bytes = $Response.RawContentStream.ToArray()
    [Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json
}

function Get-Api([string]$Path) {
    Read-Answer (Invoke-WebRequest -UseBasicParsing -Uri "$($script:address)api/$Path" -TimeoutSec 60)
}

function Send-Api([string]$Path, $Body) {
    $text = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 5))
    Read-Answer (Invoke-WebRequest -UseBasicParsing -Uri "$($script:address)api/$Path" -Method Post `
        -TimeoutSec 60 -ContentType 'application/json; charset=utf-8' -Body $text)
}

function Wait-Job([string]$Id, [int]$Limit) {
    $deadline = $clock.Elapsed.TotalSeconds + $Limit
    while ($clock.Elapsed.TotalSeconds -lt $deadline) {
        $job = Get-Api "jobs/$Id"
        if ($job.status -notin 'queued', 'running') {
            Expect ($job.status -eq 'completed') "job $($job.status): $($job.message)"
            return $job
        }
        Start-Sleep -Milliseconds 500
    }
    throw "not finished within $Limit s"
}

function Start-Studio {
    $active = (Get-Content -LiteralPath (Join-Path $root 'current.json') -Raw | ConvertFrom-Json).active
    $folder = Join-Path $root "versions\$active"
    $script:studio = Start-Process -FilePath (Join-Path $folder 'python\pythonw.exe') -PassThru `
        -ArgumentList '-I', "`"$folder\launcher.pyw`"", '--no-window', '--no-browser'
    $record = Join-Path $studioHome 'studio-instance.json'
    $deadline = $clock.Elapsed.TotalSeconds + 90
    while (-not (Test-Path -LiteralPath $record)) {
        Expect (-not $script:studio.HasExited) 'the launcher ended; see avk-studio\logs'
        Expect ($clock.Elapsed.TotalSeconds -lt $deadline) 'no answer within 90 s'
        Start-Sleep -Milliseconds 200
    }
    $port = (Get-Content -LiteralPath $record -Raw | ConvertFrom-Json).port
    $script:address = "http://127.0.0.1:$port/"
    Expect ((Get-Api 'health').home -eq $studioHome) 'the Studio uses another home folder'
}

function Stop-Studio {
    if ($script:studio -and -not $script:studio.HasExited) {
        [void](New-Item -ItemType File -Path (Join-Path $studioHome 'studio-stop') -Force)
        if (-not $script:studio.WaitForExit(30000)) {
            # Only the process this script started.
            Stop-Process -Id $script:studio.Id -Force
            throw 'the Studio did not stop on request'
        }
    }
    $script:studio = $null
}

function Get-WorkDigest {
    # Everything the person made; the Studio's own logs may change.
    $lines = foreach ($file in Get-ChildItem -LiteralPath $studioHome -Recurse -File) {
        $name = $file.FullName.Substring($studioHome.Length + 1)
        if ($name -notlike 'logs\*') { "$name $((Get-FileHash -LiteralPath $file.FullName).Hash)" }
    }
    ($lines | Sort-Object) -join "`n"
}

$saved = @{}
foreach ($item in Get-ChildItem env:) { $saved[$item.Name] = $item.Value }
$failed = $false
try {
    $Package = (Resolve-Path -LiteralPath $Package).Path
    [void](New-Item -ItemType Directory -Path $WorkRoot -Force)
    $WorkRoot = (Resolve-Path -LiteralPath $WorkRoot).Path
    if (@(Get-ChildItem -LiteralPath $WorkRoot -Force).Count) { throw "$WorkRoot is not empty" }
    if (-not $ResultFolder) { $ResultFolder = $WorkRoot }
    # A user name with a space and a letter outside ASCII. Kept short: Windows programs stop
    # at 259 characters in a path, and this folder is deeper than a real profile.
    $profileFolder = Join-Path $WorkRoot ('N' + [char]0xF8 + ' user')
    $setup = Join-Path $WorkRoot 'setup'
    $studioHome = Join-Path $profileFolder 'avk-studio'
    $windows = $env:SystemRoot
    $powershell = "$windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    foreach ($name in $saved.Keys) {
        if ($name -match '^(PYTHON|UV_|AVK_|NUMBA|VIRTUAL_ENV|CONDA|PSModulePath)') { Remove-Item "env:$name" }
    }
    $env:PATH = "$windows\System32;$windows;$windows\System32\Wbem"
    $env:USERPROFILE = $profileFolder
    $env:LOCALAPPDATA = Join-Path $profileFolder 'AppData\Local'
    $env:APPDATA = Join-Path $profileFolder 'AppData\Roaming'
    $env:TEMP = Join-Path $env:LOCALAPPDATA 'Temp'
    $env:TMP = $env:TEMP
    # Any attempt to reach the internet through the usual settings fails at once.
    foreach ($name in 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY') { Set-Item "env:$name" 'http://127.0.0.1:9' }
    foreach ($folder in $env:TEMP, $env:APPDATA) { [void](New-Item -ItemType Directory -Path $folder -Force) }
    $root = Join-Path $env:LOCALAPPDATA 'Programs\AVK Valuation Studio'
    $quiet = @('-NoShortcuts', '-NoRegistry', '-Quiet')

    Step 'developer tools are out of reach' {
        foreach ($tool in 'python', 'py', 'uv', 'git', 'node') {
            Expect (-not (Get-Command $tool -ErrorAction SilentlyContinue)) "$tool is on the path"
        }
    }
    Step 'package checksum' {
        $stated = (Get-Content -LiteralPath "$Package.sha256" -Raw).Split(' ')[0]
        Expect ((Get-FileHash -LiteralPath $Package).Hash -eq $stated) 'the zip does not match its .sha256'
    }
    Step 'extract the zip' {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($Package, $setup)
    }
    Step 'install' { [void](Invoke-Script "$setup\install.ps1" $quiet) }
    Step 'start' { Start-Studio }
    Step 'demonstration book' {
        $job = Send-Api 'workspaces/demo' @{ product = 'TERM'; count = $Policies; name = 'Clean machine' }
        [void](Wait-Job $job.id 180)
        $script:workspace = @((Get-Api 'workspaces').workspaces)[0].id
    }
    $run = @{ setup = @{ workspace = ''; run_file = 'valuation.json' } }
    Step 'check the inputs' {
        $run.setup.workspace = $script:workspace
        [void](Wait-Job (Send-Api 'check' $run).id 180)
    }
    Step 'first valuation, formulas prepared' {
        $begun = Send-Api 'runs' $run
        [void](Wait-Job $begun.job.id $RunLimit)
        $kinds = @((Get-Api "runs/$($begun.run.id)").files | ForEach-Object { $_.kind })
        Expect ($kinds -contains 'aggregate' -and $kinds -contains 'seriatim') 'a result table is missing'
    }
    Step 'second valuation' { [void](Wait-Job (Send-Api 'runs' $run).job.id $RunLimit) }
    Step 'quit' { Stop-Studio }
    $before = Get-WorkDigest
    Step 'upgrade' {
        # The same program under a second build name.
        $zip = [IO.Compression.ZipFile]::Open("$setup\payload.zip", 'Update')
        try {
            $record = Get-Content -LiteralPath "$setup\payload.json" -Raw | ConvertFrom-Json
            $record.build = "$($record.build)-next"
            $text = $record | ConvertTo-Json -Depth 5
            $zip.GetEntry('payload.json').Delete()
            $writer = New-Object IO.StreamWriter $zip.CreateEntry('payload.json').Open()
            $writer.Write($text); $writer.Dispose()
        }
        finally { $zip.Dispose() }
        [IO.File]::WriteAllText("$setup\payload.json", $text)
        [IO.File]::WriteAllText("$setup\payload.sha256", "$((Get-FileHash -LiteralPath "$setup\payload.zip").Hash)  payload.zip")
        [void](Invoke-Script "$setup\install.ps1" $quiet)
    }
    Step 'start the upgrade' { Start-Studio; Stop-Studio }
    Step 'go back' {
        [void](Invoke-Script "$root\rollback.ps1" @())
        Start-Studio
        Expect (@((Get-Api 'runs').runs).Count -eq 2) 'the earlier runs are not listed'
        Stop-Studio
    }
    Step 'remove' {
        [void](Invoke-Script "$root\uninstall.ps1" @())
        Expect (-not (Test-Path -LiteralPath $root)) 'program files are left'
    }
    Step 'the work is unchanged' { Expect ((Get-WorkDigest) -eq $before) 'a file in avk-studio changed' }
}
catch {
    $failed = $true
    Write-Host $_.Exception.Message -ForegroundColor Red
}
finally {
    if ($studio -and -not $studio.HasExited) { Stop-Process -Id $studio.Id -Force }
    foreach ($item in @(Get-ChildItem env:)) {
        if (-not $saved.ContainsKey($item.Name)) { Remove-Item "env:$($item.Name)" }
    }
    foreach ($name in $saved.Keys) { Set-Item "env:$name" $saved[$name] }
    $system = Get-CimInstance Win32_OperatingSystem
    $result = [ordered]@{
        package = [IO.Path]::GetFileName($Package); ok = (-not $failed)
        windows = "$($system.Caption) $($system.Version)"; policies = $Policies
        seconds = [Math]::Round($clock.Elapsed.TotalSeconds, 1); steps = $steps
    }
    [IO.File]::WriteAllText((Join-Path $ResultFolder 'result.json'), ($result | ConvertTo-Json -Depth 5))
    if (-not $failed) {
        # Half a gigabyte. After a failure both folders stay, to be looked at.
        foreach ($folder in $setup, $profileFolder) {
            Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}
exit [int]$failed
