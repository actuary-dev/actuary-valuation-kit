# Shared by install.ps1, rollback.ps1 and uninstall.ps1. Windows PowerShell 5.1, no
# administrator rights. An install root looks like this:
#
#   product.json            marks the folder as ours
#   current.json            the active and the previous build
#   versions\<build>\       one complete build: python\, launcher.pyw, files.txt, payload.json
#   *.ps1, install.log      these scripts and their log

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$ProductId = 'AVKValuationStudio'
$ProductName = 'AVK Valuation Studio'
$DefaultRoot = Join-Path $env:LOCALAPPDATA "Programs\$ProductName"
$RegistryKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$ProductId"
$RootScripts = @('common.ps1', 'rollback.ps1', 'uninstall.ps1')
$Utf8 = New-Object System.Text.UTF8Encoding($false)
# Keep paths with accents readable when a caller captures the script's output.
if ([Console]::IsOutputRedirected) { [Console]::OutputEncoding = $Utf8 }

function Read-Record([string]$Path) {
    [IO.File]::ReadAllText($Path, $Utf8) | ConvertFrom-Json
}

function Write-Record([string]$Path, $Value) {
    # A reader sees the old record or the new one, never half of one.
    $temporary = "$Path.tmp"
    [IO.File]::WriteAllText($temporary, ($Value | ConvertTo-Json) + "`r`n", $Utf8)
    Move-Item -LiteralPath $temporary -Destination $Path -Force
}

function Write-Log([string]$Root, [string]$Text) {
    if (Test-Path -LiteralPath $Root) {
        $line = '{0:yyyy-MM-dd HH:mm:ss}  {1}' -f (Get-Date), $Text
        [IO.File]::AppendAllText((Join-Path $Root 'install.log'), "$line`r`n", $Utf8)
    }
}

function Test-Link([string]$Path) {
    ((Get-Item -LiteralPath $Path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0
}

function Assert-OurRoot([string]$Root) {
    $marker = Join-Path $Root 'product.json'
    if (-not (Test-Path -LiteralPath $marker)) {
        throw "$Root does not hold $ProductName. Nothing was changed."
    }
    if ((Test-Link $Root) -or (Read-Record $marker).product -ne $ProductId) {
        throw "$Root does not hold $ProductName. Nothing was changed."
    }
}

function Assert-Closed([string]$Root) {
    $prefix = $Root.TrimEnd('\') + '\'
    foreach ($process in Get-Process) {
        $path = $null
        try { $path = $process.Path } catch { continue }
        if ($path -and $path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw "$ProductName is running. Choose Quit in its window, then try again."
        }
    }
}

function Get-FileDigest([string]$Path) {
    # Not Get-FileHash: it is missing when PowerShell 7 starts Windows PowerShell.
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($Path)
    try { [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
    finally { $stream.Dispose(); $sha.Dispose() }
}

function Get-FolderFiles([string]$Folder) {
    # Never follows a link out of the folder.
    $pending = New-Object System.Collections.Stack
    $pending.Push($Folder)
    while ($pending.Count) {
        foreach ($entry in (New-Object IO.DirectoryInfo $pending.Pop()).GetFileSystemInfos()) {
            $link = ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0
            if ($entry -is [IO.DirectoryInfo] -and -not $link) { $pending.Push($entry.FullName) }
            else { $entry.FullName }
        }
    }
}

function Assert-Build([string]$Folder) {
    # Every file of a build is present, unchanged and expected.
    $record = Read-Record (Join-Path $Folder 'payload.json')
    $listing = Join-Path $Folder 'files.txt'
    if ($record.product -ne $ProductId) { throw "$Folder is not a build of $ProductName." }
    if ((Get-FileDigest $listing) -ne $record.files_sha256) {
        throw 'The list of files in the build was changed.'
    }
    $expected = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        foreach ($line in [IO.File]::ReadAllLines($listing, $Utf8)) {
            $digest, $size, $name = $line.Split([char[]]' ', 3)
            if ($name -match '(^|/)\.\.(/|$)|^/|:') { throw "The build lists an unsafe name." }
            $path = Join-Path $Folder $name.Replace('/', '\')
            [void]$expected.Add($path)
            $file = New-Object IO.FileInfo $path
            if (-not $file.Exists -or $file.Length -ne [long]$size) {
                throw "A file of the build is missing or incomplete: $name"
            }
            $stream = $file.OpenRead()
            try { $found = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') }
            finally { $stream.Dispose() }
            if ($found -ne $digest) { throw "A file of the build was changed: $name" }
        }
    }
    finally { $sha.Dispose() }
    foreach ($path in Get-FolderFiles $Folder) {
        $name = $path.Substring($Folder.Length + 1)
        if ($name -in 'payload.json', 'files.txt' -or $name -match '(^|\\)__pycache__\\') { continue }
        if (-not $expected.Contains($path)) { throw "The build holds an unexpected file: $name" }
    }
}

function Remove-Build([string]$Folder) {
    # Deletes only the files the build lists (and Python's caches of them). Returns the rest.
    $listing = Join-Path $Folder 'files.txt'
    if (Test-Path -LiteralPath $listing) {
        foreach ($line in [IO.File]::ReadAllLines($listing, $Utf8)) {
            $name = $line.Split([char[]]' ', 3)[2]
            if ($name -notmatch '(^|/)\.\.(/|$)|^/|:') {
                [IO.File]::Delete((Join-Path $Folder $name.Replace('/', '\')))
            }
        }
    }
    foreach ($path in @(Get-FolderFiles $Folder)) {
        if ($path -match '\\__pycache__\\[^\\]+\.pyc$') { [IO.File]::Delete($path) }
    }
    foreach ($name in 'files.txt', 'payload.json') { [IO.File]::Delete((Join-Path $Folder $name)) }
    Remove-EmptyFolders $Folder
    if (Test-Path -LiteralPath $Folder) { Get-FolderFiles $Folder }
}

function Remove-EmptyFolders([string]$Folder) {
    $info = New-Object IO.DirectoryInfo $Folder
    if (-not $info.Exists) { return }
    foreach ($child in $info.GetDirectories()) {
        if (($child.Attributes -band [IO.FileAttributes]::ReparsePoint) -eq 0) {
            Remove-EmptyFolders $child.FullName
        }
    }
    if ($info.GetFileSystemInfos().Count -eq 0) { $info.Delete() }
}

function Remove-Tree([string]$Folder) {
    # Deletes a folder this setup made. A link inside it is removed, never followed.
    if (-not (Test-Path -LiteralPath $Folder)) { return }
    if (-not (Test-Link $Folder)) {
        foreach ($path in @(Get-FolderFiles $Folder)) {
            if ([IO.Directory]::Exists($path)) { [IO.Directory]::Delete($path) }
            else { [IO.File]::SetAttributes($path, 'Normal'); [IO.File]::Delete($path) }
        }
        Remove-EmptyFolders $Folder
    }
    else { [IO.Directory]::Delete($Folder) }
}

function Get-ShortcutPath {
    Join-Path ([Environment]::GetFolderPath('Programs')) "$ProductName.lnk"
}

function Set-Integration([string]$Root, [string]$Build, [bool]$Shortcuts, [bool]$Registry) {
    # The Start menu entry and the entry in Windows "Installed apps" follow the active build.
    $folder = Join-Path $Root "versions\$Build"
    $python = Join-Path $folder 'python\pythonw.exe'
    if ($Shortcuts) {
        $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Get-ShortcutPath))
        $link.TargetPath = $python
        $link.Arguments = '-I "{0}"' -f (Join-Path $folder 'launcher.pyw')
        $link.WorkingDirectory = [Environment]::GetFolderPath('UserProfile')
        $link.Description = $ProductName
        $link.Save()
    }
    if ($Registry) {
        $version = (Read-Record (Join-Path $folder 'payload.json')).version
        $uninstall = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{0}" -InstallRoot "{1}"' -f
            (Join-Path $Root 'uninstall.ps1'), $Root
        [void](New-Item -Path $RegistryKey -Force)
        $values = @{
            DisplayName = $ProductName; DisplayVersion = $version; Publisher = 'Actuary Valuation Kit'
            InstallLocation = $Root; UninstallString = $uninstall; DisplayIcon = $python
        }
        foreach ($name in $values.Keys) {
            [void](New-ItemProperty -Path $RegistryKey -Name $name -Value $values[$name] -Force)
        }
        foreach ($name in 'NoModify', 'NoRepair') {
            [void](New-ItemProperty -Path $RegistryKey -Name $name -Value 1 -PropertyType DWord -Force)
        }
    }
}

function Set-Active([string]$Root, [string]$Build, [string]$Previous, [bool]$Shortcuts, [bool]$Registry) {
    Write-Record (Join-Path $Root 'current.json') ([ordered]@{
        active = $Build; previous = $Previous; shortcuts = $Shortcuts; registry = $Registry
        changed = (Get-Date).ToUniversalTime().ToString('s') + 'Z'
    })
    Set-Integration $Root $Build $Shortcuts $Registry
}
