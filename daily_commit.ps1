# Daily commit script for track record (Windows PowerShell)
# Usage: .\daily_commit.ps1

$date = Get-Date -Format "yyyy-MM-dd"
git add reports/ README.md
git commit -m "track record: $date"
git push origin main

Write-Host "Published daily track record to GitHub"
