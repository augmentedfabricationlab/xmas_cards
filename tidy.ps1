# Sortiert das xmas_cards-Repo um. Im Repo-Ordner ausführen:
#   powershell -ExecutionPolicy Bypass -File .\tidy.ps1
# Danach mit `git status` prüfen, committen, pushen. Das Skript löscht sich am Ende selbst.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Move-Tracked($src, $dstDir) {
    if (-not (Test-Path -LiteralPath $src)) { Write-Host "fehlt, übersprungen: $src"; return }
    New-Item -ItemType Directory -Force -Path $dstDir | Out-Null
    git ls-files --error-unmatch -- "$src" *> $null
    if ($LASTEXITCODE -eq 0) { git mv -- "$src" "$dstDir/" } else { Move-Item -LiteralPath $src -Destination $dstDir }
    Write-Host "$src -> $dstDir/"
}

function Remove-Tracked($src) {
    if (-not (Test-Path -LiteralPath $src)) { return }
    git ls-files --error-unmatch -- "$src" *> $null
    if ($LASTEXITCODE -eq 0) { git rm -q -- "$src" } else { Remove-Item -LiteralPath $src }
    Write-Host "entfernt: $src"
}

# Live genutzte Assets
Move-Tracked "targets_blox.mind"  "assets/blox"
Move-Tracked "tree_blox_v4.gltf"  "assets/blox"
Move-Tracked "targets_stix.mind"  "assets/stix"
Move-Tracked "tree_stix_v6.gltf"  "assets/stix"
Move-Tracked "tree.gltf"          "assets/stix"
Move-Tracked "targets_tes.mind"   "assets/tes"
Move-Tracked "tree_tes_2.gltf"    "assets/tes"

# Quelldateien
Move-Tracked "Weihnachtskarte_Blocks_V3.ai"  "source/blox"
Move-Tracked "Weihnachtskarte_Sticks_V2.ai"  "source/stix"
Move-Tracked "xmas_card_stix.png"            "source/stix"
Move-Tracked "Weihnachtskarte_TES_2.ai"      "source/tes"
Move-Tracked "tree_tes.3dm"                  "source/tes"
Move-Tracked "xmas_card_tes.jpg"             "source/tes"
Move-Tracked "xmas_card_tes_qr-code.svg"     "source/tes"

# Alte Modellversionen
foreach ($f in "tree_blox.gltf","tree_blox_v2.gltf","tree_blox_v3.gltf") { Move-Tracked $f "archive/blox" }
foreach ($f in "tree_stix.gltf","tree_stix_v2.gltf","tree_stix_v3.gltf","tree_stix_v4.gltf","tree_stix_v5.gltf","tree_flipped.gltf") { Move-Tracked $f "archive/stix" }
Move-Tracked "tree_tes.gltf" "archive/tes"

# Backups und Kopien (bleiben in der Git-History)
foreach ($f in "tree_tes.3dmbak","tree_tes.gltfbak","tree_tes_2.gltfbak","tes - Kopie.html") { Remove-Tracked $f }

git add -- README.md .gitignore index.html blox.html stix.html tes.html
Remove-Item -LiteralPath $PSCommandPath
Write-Host "`nFertig. Jetzt: git status, dann committen und pushen."
