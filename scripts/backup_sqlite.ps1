param(
    [string]$DbPath = "instance\lifelink.db",
    [string]$BackupDir = "backups"
)

if (-not (Test-Path $DbPath)) {
    Write-Error "Database file not found: $DbPath"
    exit 1
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$target = Join-Path $BackupDir "lifelink_$timestamp.db"

# Use Python sqlite3 online backup API for transaction-safe SQLite backups
.\.venv\Scripts\python.exe -c "import sqlite3; src=sqlite3.connect(r'$DbPath'); dst=sqlite3.connect(r'$target'); src.backup(dst); dst.close(); src.close(); print('Backup created:', r'$target')"
