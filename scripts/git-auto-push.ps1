param(
    [string]$Message
)

if (-not $Message) {
    $Message = "Auto update $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
}

Write-Host "Staging all changes..."
git add -A

Write-Host "Checking for staged changes..."
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
    Write-Host "Committing with message: $Message"
    git commit -m "$Message"
    Write-Host "Pushing to current remote/branch..."
    git push
} else {
    Write-Host "No staged changes detected, skipping commit."
}
