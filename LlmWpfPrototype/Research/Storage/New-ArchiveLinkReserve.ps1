# Run this only on the WLB workstation if Windows denies unprivileged file symlinks.
# Creates empty, single-use links on E:. Never reads or changes solver results.
[CmdletBinding()]
param([ValidateRange(1,4096)] [int]$Cases = 1024)
$ErrorActionPreference = 'Stop'
$sourceId = '\\?\Volume{6b911275-ca64-46db-94a5-608d55f51e7d}\'
$targetId = '\\?\Volume{8742a642-0000-0000-0000-100000000000}\'
$drive = Get-Volume -DriveLetter F
if ($drive.UniqueId -ne $targetId -or $drive.FileSystemLabel -ne 'WLB' -or
    $drive.FileSystem -ne 'NTFS' -or (Get-Volume -DriveLetter E).UniqueId -ne $sourceId) {
    throw 'Expected the local E: workspace and NTFS WLB on F:.'
}
if ($PSVersionTable.PSVersion -lt [version]'7.2') {
    throw 'Please use PowerShell 7 or later.'
}
$root = 'E:\ANSYS_APDL_Workspace'
function Initialize-RealDirectory([string]$Path) {
    if (-not [IO.Directory]::Exists($Path)) { [void][IO.Directory]::CreateDirectory($Path) }
    if ([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint) {
        throw "Unexpected reparse point at $Path"
    }
}
Initialize-RealDirectory $root
Initialize-RealDirectory "$root\archive_state"
Initialize-RealDirectory "$root\archive_state\links"
$extra = [int][Math]::Ceiling($Cases / 8.0)
$capacity = [ordered]@{rst=2*$Cases; mode=$Cases; full=$Cases; esav=$extra; emat=$extra; r001=$extra}
foreach ($ext in $capacity.Keys) {
    $dir = "$root\archive_state\links\$ext"
    Initialize-RealDirectory $dir
    for ($i = 0; $i -lt $capacity[$ext]; $i++) {
        $id = [Guid]::NewGuid().ToString('N')
        $target = $targetId + 'ANSYS_Archive\Auto\' + $id.Substring(0,2) + '\' + $id + '.' + $ext
        [void][IO.File]::CreateSymbolicLink("$dir\$id.link", $target)
    }
    Write-Output "$ext $($capacity[$ext])"
}
