param(
    [string]$Repo = "2836240651/juhepingtaifabumeiti",
    [Parameter(Mandatory = $true)]
    [string]$Tag,
    [string]$ZipPath = "artifacts\automedia-login-agent.zip",
    [string]$MetaPath = "artifacts\automedia-login-agent.meta.json",
    [string]$Title = "AutoMedia Login Agent Portable",
    [switch]$Latest
)

$ErrorActionPreference = "Stop"
$token = $env:GITHUB_TOKEN
if (-not $token) {
    Write-Error "Set GITHUB_TOKEN (repo scope) before upload."
}

$zip = Resolve-Path $ZipPath
if (-not (Test-Path $zip)) {
    Write-Error "Zip not found: $ZipPath. Run: python scripts/build_portable_agent.py"
}

$notes = "Portable login agent (Python + Chrome embedded)."
if (Test-Path $MetaPath) {
    $meta = Get-Content $MetaPath -Raw | ConvertFrom-Json
    $notes = @(
        "Portable login agent for ops machines (no system Python required).",
        "",
        "Python: $($meta.python_version)",
        "Chrome: $($meta.chrome_version)",
        "SHA256: $($meta.sha256)",
        "Size: $([math]::Round($meta.size_bytes / 1MB, 1)) MB",
        "Built: $($meta.built_at)"
    ) -join "`n"
}

$headers = @{
    Authorization = "Bearer $token"
    Accept        = "application/vnd.github+json"
    "X-GitHub-Api-Version" = "2022-11-28"
}

$body = @{
    tag_name         = $Tag
    name             = $Title
    body             = $notes
    draft            = $false
    prerelease       = $false
    make_latest      = if ($Latest) { "true" } else { "legacy" }
} | ConvertTo-Json

$release = Invoke-RestMethod `
    -Uri "https://api.github.com/repos/$Repo/releases" `
    -Method Post `
    -Headers $headers `
    -Body $body `
    -ContentType "application/json; charset=utf-8"

$uploadUrl = $release.upload_url -replace "\{.*$", "?name=automedia-login-agent.zip"
Write-Host "Uploading to $uploadUrl"

$uploadHeaders = @{
    Authorization = "Bearer $token"
    Accept        = "application/vnd.github+json"
    "Content-Type" = "application/zip"
}

Invoke-RestMethod `
    -Uri $uploadUrl `
    -Method Post `
    -Headers $uploadHeaders `
    -InFile $zip

Write-Host "Done. Release: $($release.html_url)"
Write-Host "Download: https://github.com/$Repo/releases/latest/download/automedia-login-agent.zip"
