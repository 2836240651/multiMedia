param(
    [Parameter(Mandatory = $true)]
    [string]$Root
)

$Root = $Root.TrimEnd('\', '/')
$vbs = Join-Path $Root 'scripts\run-agent-hidden.vbs'
$shell = New-Object -ComObject WScript.Shell
$shortcutName = 'AutoMedia Douyin Agent.lnk'

foreach ($folder in @(
        [Environment]::GetFolderPath('Desktop'),
        [Environment]::GetFolderPath('Startup')
    )) {
    $path = Join-Path $folder $shortcutName
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = 'wscript.exe'
    $link.Arguments = "`"$vbs`""
    $link.WorkingDirectory = $Root
    $link.Save()
}
