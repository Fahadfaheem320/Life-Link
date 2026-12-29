param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$DbPath = "instance\lifelink.db"
)

if (-not (Test-Path $BackupFile)) {
    Write-Error "Backup file not found: $BackupFile"
    exit 1
}

$confirm = Read-Host "This will overwrite '$DbPath'. Stop the app first. Type RESTORE to continue"
if ($confirm -ne "RESTORE") {
    Write-Host "Restore cancelled."
    exit 0
}

$parent = Split-Path -Parent $DbPath
if ($parent) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
.\.venv\Scripts\python.exe -c "import sqlite3; src=sqlite3.connect(r'$BackupFile'); dst=sqlite3.connect(r'$DbPath'); src.backup(dst); dst.close(); src.close(); print('Database restored from:', r'$BackupFile')"
