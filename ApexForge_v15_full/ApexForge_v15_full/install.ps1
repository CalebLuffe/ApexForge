# ApexForge v15 installer. Unzip into a SEPARATE folder (e.g. Downloads\apexforge_v15), open PowerShell there and run:
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#   (or:  .\install.ps1 -Target "D:\ApexForge\experimental")
param([string]$Target = "D:\ApexForge\experimental")
if (-not (Test-Path $Target)) { Write-Host "Folder not found: $Target"; exit 1 }
$here = (Resolve-Path (Split-Path -Parent $MyInvocation.MyCommand.Path)).Path.TrimEnd('\')
$tgt = (Resolve-Path $Target).Path.TrimEnd('\')
if ($here -ieq $tgt) { Write-Host "Run this from the unzipped folder, not from $Target (it would copy each file onto itself). Unzip somewhere else, e.g. Downloads, and run it there."; exit 1 }
$bak = Join-Path $Target ("backup_before_v15_" + (Get-Date -Format "yyyyMMdd_HHmmss"))
New-Item -ItemType Directory -Path $bak | Out-Null
foreach ($f in Get-ChildItem $here -Filter "apex_*.py") {
    $dst = Join-Path $Target $f.Name
    if (Test-Path $dst) { Copy-Item $dst $bak -Force }
    Copy-Item $f.FullName $dst -Force
    Write-Host ("installed " + $f.Name)
}
foreach ($n in "ApexForgeAuto.py","ApexForgeSingle.py") {
    $src = Join-Path $here $n; $dst = Join-Path $Target $n
    if (Test-Path $src) { if (Test-Path $dst) { Copy-Item $dst $bak -Force }; Copy-Item $src $dst -Force; Write-Host ("installed " + $n) }
}
Remove-Item -Recurse -Force (Join-Path $Target "__pycache__") -ErrorAction SilentlyContinue
Write-Host ("Old files saved in " + $bak)
Write-Host "Start it with:  py -3.15 ApexForgeAuto.py"
