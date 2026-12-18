# Removes the program. The person's own work (%USERPROFILE%\avk-studio) always stays.
param([string]$InstallRoot = $PSScriptRoot, [switch]$RemoveCache)
. (Join-Path $PSScriptRoot 'common.ps1')

try {
    $root = [IO.Path]::GetFullPath($InstallRoot).TrimEnd('\')
    Assert-OurRoot $root
    Assert-Closed $root
    # A folder in use cannot be removed, and this script starts inside it.
    Set-Location -LiteralPath $env:SystemRoot
    [IO.Directory]::SetCurrentDirectory($env:SystemRoot)
    $state = Join-Path $root 'current.json'
    $current = if (Test-Path -LiteralPath $state) { Read-Record $state } else { $null }
    if ($current -and $current.shortcuts) {
        Remove-Item -LiteralPath (Get-ShortcutPath) -Force -ErrorAction SilentlyContinue
    }
    if ($current -and $current.registry -and (Test-Path -Path $RegistryKey)) {
        # Another installation may have taken over the entry since.
        if ((Get-ItemProperty -Path $RegistryKey).InstallLocation -eq $root) {
            Remove-Item -Path $RegistryKey -Recurse -Force
        }
    }
    $versions = Join-Path $root 'versions'
    if (Test-Path -LiteralPath $versions) {
        foreach ($folder in Get-ChildItem -LiteralPath $versions -Directory) {
            if (-not (Test-Link $folder.FullName)) { [void]@(Remove-Build $folder.FullName) }
        }
    }
    foreach ($name in @('product.json', 'current.json', 'install.log') + $RootScripts) {
        Remove-Item -LiteralPath (Join-Path $root $name) -Force -ErrorAction SilentlyContinue
    }
    Remove-EmptyFolders $root
    if ($RemoveCache) {
        $cache = Join-Path $env:LOCALAPPDATA 'avk\Cache'
        if ((Test-Path -LiteralPath $cache) -and -not (Test-Link $cache)) {
            Remove-Item -LiteralPath $cache -Recurse -Force
        }
    }
    Write-Host "$ProductName was removed."
    if (Test-Path -LiteralPath $root) {
        Write-Host 'These files were not part of the program and are still there:'
        foreach ($path in Get-FolderFiles $root) { Write-Host "  $path" }
    }
    $work = Join-Path $env:USERPROFILE 'avk-studio'
    if (Test-Path -LiteralPath $work) { Write-Host "Your workspaces, runs and workbooks are still in $work" }
    exit 0
}
catch {
    Write-Host "Not removed: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
