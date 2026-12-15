# GoldenGateXFCE

Ein macOS‑27‑„Golden Gate“‑inspirierter Desktop für **XFCE 4.20** (getestet auf Debian 13 „trixie“, auch per xrdp mit HiDPI‑Skalierung 2×).

> Kein offizielles Apple‑Projekt und nicht mit Apple verbunden. „macOS“ ist eine Marke von Apple Inc.
> Es werden keine Apple‑Grafiken, ‑Schriften oder ‑Wallpaper mitgeliefert.

![Desktop mit Menüleiste, Dock und Widgets](screenshots/desktop.png)

| Launchpad | Aktivitätsanzeige |
|---|---|
| ![Launchpad](screenshots/launchpad.png) | ![Aktivitätsanzeige – GPU](screenshots/taskmanager-gpu.png) |
| **Widgets** | **Aktivitätsanzeige auf dem Desktop** |
| ![Widgets](screenshots/widgets.png) | ![Desktop mit Aktivitätsanzeige](screenshots/desktop-taskmanager.png) |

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
| **Widgets** | Glas‑Karten im macOS‑Widget‑Stil oben rechts: **App‑Ablage** (Apps per Klick starten, per Drag & Drop hinzufügen, Rechtsklick zum Sortieren/Entfernen) und optional **Proxmox‑Status** (Cluster, Speicher, CPU/RAM/Disk) |
| **Kontrollzentrum** (Symbol neben der Uhr) | Glas‑Panel wie bei macOS: Netzwerk, Bildschirmfoto, Sperren, Aktivitätsanzeige, Einstellungen sowie Regler für **Helligkeit**, **Lautstärke** (inkl. Stumm) und **Hintergrund hell ↔ dunkel** (mit „Auto“ nach Tageszeit). Helligkeit nutzt die Hintergrundbeleuchtung oder – z. B. per xrdp – eine klick‑durchlässige Abdunklung |
| **Wallpaper** | stufenlos zwischen Hell‑ und Dunkelbild überblendet; folgt automatisch der Tageszeit (hell 8–17 Uhr, dunkel 20–6 Uhr, weiche Übergänge). Mitgeliefert: selbst gerenderte Golden‑Gate‑Szene; **macOS‑Dynamic‑Wallpaper (.heic) lassen sich importieren** |
| **Mehrere Monitore** | Wallpaper je Monitor; bei sehr breiten Sitzungen (z. B. xrdp mit drei 5K‑Monitoren, > 8192 px), in denen xfdesktop nichts zeichnet, übernimmt `desktop_bg.py` den Hintergrund (Desktopsymbole entfallen dann) |
| **Desktopsymbole** | Rechtsklick auf den Desktop → *Desktopsymbole ein‑/ausblenden* (wie unter Windows) |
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

Benötigte Pakete: `xfce4-docklike-plugin xfce4-genmon-plugin xfce4-whiskermenu-plugin xfce4-pulseaudio-plugin python3-gi gir1.2-gtk-3.0 python3-pil python3-psutil python3-requests libheif1 libheif-plugin-libde265 x11-utils curl git xz-utils unzip xdg-user-dirs`

## Eigenes Wallpaper

Ein dynamisches macOS‑Wallpaper (`.heic` mit Hell‑ und Dunkelvariante) übernehmen:

```bash
~/.local/share/goldengate/dynamic-wallpaper --import ~/Downloads/Dynamic.heic
```

Die Bilder landen in `~/Bilder/GoldenGate/`, der Regler im Kontrollzentrum blendet zwischen ihnen über.
Eigenes Bildpaar: `dynamic-wallpaper --set hell.jpg dunkel.jpg`; fest einstellen: `--mix 0..100`, zurück zur Tageszeit: `--auto`.
Benötigt `libheif1` und `libheif-plugin-libde265` (installiert `./install.sh --deps` mit).

## Widgets

Die **App‑Ablage** startet automatisch. Apps lassen sich aus Thunar/Launchpad als `.desktop`‑Datei auf die Karte ziehen
oder per Rechtsklick → *App hinzufügen…* wählen. Die Liste steht in `~/.config/goldengate/app-widget.ini`.

Die **Proxmox‑Widgets** brauchen ein API‑Token (Rolle `PVEAuditor` genügt):

```bash
cp ~/.config/pve-widget/config.ini.example ~/.config/pve-widget/config.ini
nano ~/.config/pve-widget/config.ini     # url, token_id, token_secret eintragen
python3 ~/.local/share/goldengate/pve_widget.py --test   # Verbindung prüfen
./install.sh                               # richtet den Autostart ein
```

Ohne Proxmox‑Konfiguration rückt die App‑Ablage automatisch nach oben.

## Remote-Desktop (xrdp)

GoldenGateXFCE läuft auch per RDP (getestet mit xrdp 0.10 und GPU‑Beschleunigung). Erfahrungen daraus:

- **Ton:** Debian 13 hat kein xrdp‑Modul für PulseAudio mehr. `install.sh --deps` installiert in
  xrdp‑Umgebungen `pipewire-audio pipewire-module-xrdp` (ersetzt PulseAudio); danach einmal neu anmelden.
  Ausgabe ist dann `xrdp-sink`, die Lautstärke im Kontrollzentrum steuert sie.
- **Flüssiges Bild:** In `/etc/xrdp/gfx.toml` H.264 vor RemoteFX stellen – mit `xrdp-accel-assist`
  kodiert dann die GPU statt der CPU (bei uns sank die Xorg‑Last von > 90 % auf ~13 %):
  `order = [ "H.264", "RFX" ]`, danach neu verbinden.
- **Mehrere Monitore:** Menüleiste und Dock sitzen auf dem primären Monitor. Ist die Gesamtfläche
  breiter oder höher als 8192 px (z. B. drei 5K‑Monitore), zeichnet xfdesktop keinen Hintergrund mehr –
  dann übernimmt `desktop_bg.py`. Besser: die Gesamtauflösung im RDP‑Client auf höchstens 8192 px Breite (z. B. 4K) begrenzen.
- **Auflösung beim Verbinden:** gespeicherte XFCE‑Anzeigeprofile werden per xrdp nicht automatisch
  angewendet (sonst überschreiben sie die Auflösung des RDP‑Clients). Wechselt die Auflösung beim
  Neuverbinden, passt `desktop_bg.py` xfdesktop und Wallpaper automatisch an.
- Fensterschatten sind abgeschaltet, das spart Compositing‑Arbeit.

## Entfernen

```bash
./uninstall.sh             # Programme entfernen, gesicherte XFCE-Konfiguration zurückspielen
./uninstall.sh --themes    # zusätzlich Themes, Icons, Cursor und Schrift löschen
```

## Aufbau

```
bin/        spotlight.py, launchpad.py, taskmanager.py, controlcenter.py, goldengate_wall.py,
            dynamic-wallpaper, desktop-icons-toggle, active-app, dock-position, welcome*
widgets/    app_widget.py (App-Ablage), pve_widget.py (Proxmox-Status + gemeinsamer Widget-Stil)
config/     gtk.css (Menüleiste/Dock), docklike.rc, pve-widget.ini.example
screenshots/
assets/     Brücken-Logo, Wallpaper (Tag/Nacht)
tools/      make_goldengate.py – erzeugt die Wallpaper neu
```

## Lizenz

Eigener Code und Grafiken: MIT (siehe `LICENSE`).
Die heruntergeladenen Themes, Icons, Cursor und Schriften stehen unter den Lizenzen ihrer Projekte (GPL‑3.0 bzw. OFL‑1.1).
