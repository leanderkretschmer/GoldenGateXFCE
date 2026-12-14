# GoldenGateXFCE

Ein macOS‑27‑„Golden Gate“‑inspirierter Desktop für **XFCE 4.20** (getestet auf Debian 13 „trixie“, auch per xrdp mit HiDPI‑Skalierung 2×).

> Kein offizielles Apple‑Projekt und nicht mit Apple verbunden. „macOS“ ist eine Marke von Apple Inc.
> Es werden keine Apple‑Grafiken, ‑Schriften oder ‑Wallpaper mitgeliefert.

## Was drin ist

| Bereich | Umsetzung |
|---|---|
| **Fenster & Programme** | [MacTahoe‑Dark](https://github.com/vinceliuice/MacTahoe-gtk-theme) mit Ampel‑Knöpfen links, HiDPI‑Fensterrahmen |
| **Icons / Cursor / Schrift** | [MacTahoe‑Icons](https://github.com/vinceliuice/MacTahoe-icon-theme), [apple_cursor](https://github.com/ful1e5/apple_cursor), [Inter](https://github.com/rsms/inter) |
| **Menüleiste** | transparent, eigenes Brücken‑Logo als Menü (inkl. Abmelden/Neustart), **Name der aktiven App** in Fett, Tray, Lautstärke, Suche, Uhr |
| **Dock** | [Docklike](https://docs.xfce.org/panel-plugins/xfce4-docklike-plugin/start): ein Symbol pro App, Punkt für laufende Apps, per Drag sortierbar, Glas‑Optik, schwebt mit Abstand zum Rand |
| **Spotlight** (`Super`+`Leertaste`) | eigene Suche: Programme, Rechner (`12*7+3`), Websuche |
| **Launchpad** (`Super`+`A`) | alle Programme im Vollbild‑Raster über dem weichgezeichneten Wallpaper, mit Seiten & Suche |
| **Aktivitätsanzeige** (`Strg`+`Umschalt`+`Esc`) | Taskmanager: Prozesse (sortierbar, beenden) und Leistung für CPU (je Kern), RAM, Datenträger, Netzwerk und **NVIDIA‑GPUs** (via `nvidia-smi`) mit 60‑s‑Verlauf |
| **Wallpaper** | selbst gerenderte Golden‑Gate‑Szene (Tag/Nacht), automatischer Wechsel 7/19 Uhr |
| **Terminal** | dunkles Farbschema, Innenabstand, ohne Menüleiste |
| **SSH‑Begrüßung** (optional) | Hostname als Blockschrift + Systeminfos inkl. GPU |

## Installation

```bash
git clone https://github.com/leanderkretschmer/GoldenGateXFCE.git
cd GoldenGateXFCE
./install.sh --deps        # --deps installiert fehlende Pakete per sudo apt
```

Optionen: `--no-themes` (keine Downloads), `--ssh-welcome` (Begrüßung bei SSH‑Login).

Das Skript läuft als normaler Benutzer in der laufenden XFCE‑Sitzung, sichert vorher
`~/.config/xfce4`, `gtk.css` und `.bashrc` und lädt die Themes direkt von den Original‑Projekten.

Benötigte Pakete: `xfce4-docklike-plugin xfce4-genmon-plugin xfce4-whiskermenu-plugin xfce4-pulseaudio-plugin python3-gi gir1.2-gtk-3.0 python3-pil python3-psutil x11-utils curl git xz-utils unzip xdg-user-dirs`

## Eigenes Wallpaper

Bilder nach `~/Bilder/GoldenGate/` (bzw. dem XDG‑Bilderordner) legen – sie haben Vorrang vor den mitgelieferten.
Steht `day`/`light` bzw. `night`/`dark` im Dateinamen, wird zwischen Tag‑ und Nachtbild gewechselt.
Das Original‑Wallpaper von macOS findest du auf einem Mac unter `/System/Library/Desktop Pictures/`.

## Entfernen

```bash
./uninstall.sh             # Programme entfernen, gesicherte XFCE-Konfiguration zurückspielen
./uninstall.sh --themes    # zusätzlich Themes, Icons, Cursor und Schrift löschen
```

## Aufbau

```
bin/        spotlight.py, launchpad.py, taskmanager.py, active-app, dynamic-wallpaper, dock-position, welcome*
config/     gtk.css (Menüleiste/Dock), docklike.rc
assets/     Brücken-Logo, Wallpaper (Tag/Nacht)
tools/      make_goldengate.py – erzeugt die Wallpaper neu
```

## Lizenz

Eigener Code und Grafiken: MIT (siehe `LICENSE`).
Die heruntergeladenen Themes, Icons, Cursor und Schriften stehen unter den Lizenzen ihrer Projekte (GPL‑3.0 bzw. OFL‑1.1).
