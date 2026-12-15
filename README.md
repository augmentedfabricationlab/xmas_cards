# xmas_cards

AR-Weihnachtskarten der Professur für Digital Fabrication (TUM), gebaut mit A-Frame und MindAR.

Doku zu MindAR: https://hiukim.github.io/mind-ar-js-doc/

## Karten

| Seite        | Karte            | Target                          | Modell                             |
|--------------|------------------|---------------------------------|------------------------------------|
| `index.html` | Sticks (Urversion) | `assets/stix/targets_stix.mind` | `assets/stix/tree.gltf`            |
| `stix.html`  | Sticks (2024)    | `assets/stix/targets_stix.mind` | `assets/stix/tree_stix_v6.gltf`    |
| `blox.html`  | Blocks (2024)    | `assets/blox/targets_blox.mind` | `assets/blox/tree_blox_v4.gltf`    |
| `tes.html`   | TES (2025)       | `assets/tes/targets_tes.mind`   | `assets/tes/tree_tes_2.gltf`       |
| `spaicr.html` | SPAICR (2026)   | `assets/spaicr/targets_spaicr.mind` | `assets/spaicr/tree_spaicr.gltf` |
| `terrahabita.html` | TerraHabita (2026) | `assets/terrahabita/targets_terrahabita.mind` | `assets/terrahabita/tree_terrahabita.gltf` |

Die HTML-Seiten bleiben im Root, weil die QR-Codes auf den gedruckten Karten auf sie zeigen.
Targets und Modelle werden über jsDelivr aus `main` geladen (`cdn.jsdelivr.net/gh/augmentedfabricationlab/xmas_cards@main/...`).
Nach einem Push kann es dauern, bis jsDelivr geänderte Dateien ausliefert.
`spaicr.html` und `terrahabita.html` laden Target und Modell dagegen relativ direkt von GitHub Pages (schneller Start, kein jsDelivr-Cache) und zeigen einen Ladebildschirm, bis Kamera und Tracking bereit sind.

## Animation (SPAICR, TerraHabita)

Die Bäume von SPAICR (Ziegel) und TerraHabita (Holzstäbe, Geometrie aus dem TES-Baum) haben eine eingebackene
glTF-Animation `build_loop` (12,5 s, Endlosschleife): Der Baum steht zuerst fertig da, dann heben die Teile
einzeln ab (von oben), fallen danach einzeln wieder von oben ein (von unten nach oben) und der Baum steht wieder. Abgespielt wird sie mit `animation-mixer` aus aframe-extras
(zusätzliches Script in `spaicr.html` und `terrahabita.html`).

Neu erzeugen (z. B. für andere Farben oder Timing):

```
python tools/make_trees.py assets/tes/tree_tes_2.gltf <ausgabeordner>
```

## Ordner

- `assets/<karte>/` – live genutzte Targets (`.mind`) und Modelle (`.gltf`)
- `source/<karte>/` – Quelldateien: Illustrator-Layouts, Rhino-Modell, Kartenbilder, QR-Code
- `tools/` – Karten-Editor und Skripte, u. a. `make_trees.py` für die animierten Bäume
- `archive/<karte>/` – ältere Modellversionen, von keiner Seite mehr verwendet
