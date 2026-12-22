# Installs or upgrades AVK Valuation Studio for the current Windows user.
# The old build stays active until the new one is complete and has started once.
param(
    [string]$InstallRoot,
    [switch]$NoShortcuts,
    [switch]$NoRegistry,
    [switch]$NoSmokeTest,
    [switch]$AllowDowngrade,
    [switch]$Quiet
)
. (Join-Path $PSScriptRoot 'common.ps1')

function Say([string]$Text) { if (-not $Quiet) { Write-Host $Text } }

function Assert-Ready([string]$Root, $New) {
    if (-not [Environment]::Is64BitOperatingSystem -or [Environment]::OSVersion.Version.Major -lt 10) {
        throw "$ProductName needs 64-bit Windows 10 or later."
    }
    $zip = Join-Path $PSScriptRoot 'payload.zip'
    $stated = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'payload.sha256')).Split(' ')[0]
    if (-not (Test-Path -LiteralPath $zip) -or (Get-FileDigest $zip) -ne $stated) {
        throw 'The package is incomplete or was changed. Download it again.'
    }
    # Windows programs stop at 259 characters in a path.
    $longest = "$Root\versions\$($New.build).partial\".Length + $New.longest_path
    if ($longest -gt 259) {
        throw "The folder name is $($longest - 259) characters too long. Choose a shorter -InstallRoot, for example C:\AVK."
    }
    $drive = New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($Root))
    $needed = 2 * [long]$New.bytes
    if ($drive.AvailableFreeSpace -lt $needed) {
        throw ('{0} needs {1:N0} MB free; {2:N0} MB are free.' -f $drive.Name, ($needed / 1MB), ($drive.AvailableFreeSpace / 1MB))
    }
    if (Test-Path -LiteralPath $Root) {
        if (Test-Link $Root) { throw "$Root is a link to another folder. Choose an ordinary folder." }
        if (Test-Path -LiteralPath (Join-Path $Root 'product.json')) { Assert-OurRoot $Root }
        elseif (@(Get-ChildItem -LiteralPath $Root -Force).Count) {
            throw "$Root already holds other files. Choose an empty folder."
        }
        Assert-Closed $Root
    }
}

function Install-Build([string]$Root, $New) {
    # Extract beside the active build, check every file, start it once, then give it its name.
    $versions = Join-Path $Root 'versions'
    $final = Join-Path $versions $New.build
    $partial = "$final.partial"
    Remove-Tree $partial
    [void](New-Item -ItemType Directory -Path $partial -Force)
    try {
        Say 'Copying files...'
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory((Join-Path $PSScriptRoot 'payload.zip'), $partial)
        Say 'Checking files...'
        Assert-Build $partial
        if (-not $NoSmokeTest) {
            Say 'Starting once...'
            $python = Join-Path $partial 'python\python.exe'
            $code = 'import avk.api, fastapi, polars, numba, uvicorn; print(avk.api.version())'
            $answer = & $python -I -c $code
            if ($LASTEXITCODE -ne 0 -or $answer -ne $New.version) {
                throw 'The installed files do not start on this computer.'
            }
        }
        if (Test-Path -LiteralPath $final) {
            # A repair: the files just checked take the place of the installed ones.
            $replaced = "$final.replaced"
            Remove-Tree $replaced
            Move-Item -LiteralPath $final -Destination $replaced
            Move-Item -LiteralPath $partial -Destination $final
            [void]@(Remove-Build $replaced)
        }
        else { Move-Item -LiteralPath $partial -Destination $final }
    }
    catch {
        Remove-Tree $partial
        throw
    }
}

$created = $false
$root = $DefaultRoot
try {
    if (-not $InstallRoot) { $InstallRoot = $DefaultRoot }
    $root = [IO.Path]::GetFullPath($InstallRoot).TrimEnd('\')
    $new = Read-Record (Join-Path $PSScriptRoot 'payload.json')
    Say "$ProductName $($new.build)"
    Assert-Ready $root $new
    $active = $null; $previous = $null
    $state = Join-Path $root 'current.json'
    if (Test-Path -LiteralPath $state) {
        $current = Read-Record $state
        $active = $current.active; $previous = $current.previous
        $old = Read-Record (Join-Path $root "versions\$active\payload.json")
        if ([version]$new.version -lt [version]$old.version -and -not $AllowDowngrade) {
            throw "Version $($old.version) is installed, which is newer than $($new.version). Use -AllowDowngrade to go back."
        }
    }
    $created = -not (Test-Path -LiteralPath $root)
    [void](New-Item -ItemType Directory -Path (Join-Path $root 'versions') -Force)
    Write-Record (Join-Path $root 'product.json') ([ordered]@{ product = $ProductId })
    Install-Build $root $new
    foreach ($name in $RootScripts) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $root -Force
    }
    if ($active -and $active -ne $new.build) { $previous = $active }
    if ($previous -eq $new.build) { $previous = $active }
    if (-not $previous) { $previous = '' }
    Set-Active $root $new.build $previous (-not $NoShortcuts) (-not $NoRegistry)
    Write-Log $root "Installed $($new.build)"
    foreach ($folder in Get-ChildItem -LiteralPath (Join-Path $root 'versions') -Directory) {
        if ($folder.Name -notin $new.build, $previous) { [void]@(Remove-Build $folder.FullName) }
    }
    if ($NoShortcuts) { Say "Installed in $root" }
    else { Say "Installed. Open '$ProductName' from the Start menu." }
    exit 0
}
catch {
    if ($created -and -not (Test-Path -LiteralPath (Join-Path $root 'current.json'))) {
        # A first installation that failed leaves nothing behind.
        Remove-Item -LiteralPath (Join-Path $root 'product.json') -Force -ErrorAction SilentlyContinue
        Remove-EmptyFolders $root
    }
    elseif (Test-Path -LiteralPath (Join-Path $root 'product.json') -ErrorAction SilentlyContinue) {
        Write-Log $root "Not installed: $($_.Exception.Message)"
    }
    Write-Host "Not installed: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
