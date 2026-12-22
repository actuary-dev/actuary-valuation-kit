# Goes back to the build that was active before the last upgrade. Run it again to return.
param([string]$InstallRoot = $PSScriptRoot)
. (Join-Path $PSScriptRoot 'common.ps1')

try {
    $root = [IO.Path]::GetFullPath($InstallRoot).TrimEnd('\')
    Assert-OurRoot $root
    Assert-Closed $root
    $current = Read-Record (Join-Path $root 'current.json')
    if (-not $current.previous) { throw 'There is no earlier version to go back to.' }
    $folder = Join-Path $root "versions\$($current.previous)"
    if (-not (Test-Path -LiteralPath $folder)) { throw 'The earlier version is no longer on this computer.' }
    Assert-Build $folder
    Set-Active $root $current.previous $current.active $current.shortcuts $current.registry
    Write-Log $root "Went back to $($current.previous)"
    Write-Host "$ProductName $($current.previous) is active. Your work was not changed."
    exit 0
}
catch {
    Write-Host "Nothing was changed: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
