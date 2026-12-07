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

Die HTML-Seiten bleiben im Root, weil die QR-Codes auf den gedruckten Karten auf sie zeigen.
Targets und Modelle werden über jsDelivr aus `main` geladen (`cdn.jsdelivr.net/gh/augmentedfabricationlab/xmas_cards@main/...`).
Nach einem Push kann es dauern, bis jsDelivr geänderte Dateien ausliefert.

## Ordner

- `assets/<karte>/` – live genutzte Targets (`.mind`) und Modelle (`.gltf`)
- `source/<karte>/` – Quelldateien: Illustrator-Layouts, Rhino-Modell, Kartenbilder, QR-Code
- `archive/<karte>/` – ältere Modellversionen, von keiner Seite mehr verwendet
