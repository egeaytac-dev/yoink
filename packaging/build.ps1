param(
    [string]$Python = 'python',
    [string]$Spec = 'packaging/pyinstaller.spec'
)

Write-Host "Building with PyInstaller using spec: $Spec"
try {
    & $Python -m pip install --user pyinstaller
} catch {
    Write-Warning "Failed to install pyinstaller via pip: $_"
}

# Ensure we run PyInstaller from the repository root so relative paths in the spec work
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Push-Location $repoRoot
try {
    & $Python -m PyInstaller $Spec
} catch {
    Write-Error "PyInstaller build failed: $_"
    Pop-Location
    exit 1
} finally {
    Pop-Location
}
