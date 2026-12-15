#!/usr/bin/env bash
# GoldenGateXFCE – macOS-27-„Golden Gate“-inspirierter Look für XFCE 4.20
#
#   ./install.sh                 alles installieren und anwenden
#   ./install.sh --deps          fehlende Debian-Pakete per sudo apt nachinstallieren
#   ./install.sh --no-themes     Themes/Icons/Cursor/Schrift nicht herunterladen
#   ./install.sh --ssh-welcome   zusätzlich SSH-Begrüßung in ~/.bashrc eintragen
#
# Vorher wird ~/.config/xfce4 gesichert; ./uninstall.sh stellt es wieder her.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
CONF="${XDG_CONFIG_HOME:-$HOME/.config}"
GG="$SHARE/goldengate"
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP="$CONF/xfce4.goldengate-backup-$STAMP"

DO_DEPS=0; DO_THEMES=1; DO_WELCOME=0
for a in "$@"; do
  case "$a" in
    --deps) DO_DEPS=1 ;;
    --no-themes) DO_THEMES=0 ;;
    --ssh-welcome) DO_WELCOME=1 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "Unbekannte Option: $a" >&2; exit 2 ;;
  esac
done

c_ok=$'\e[32m'; c_warn=$'\e[33m'; c_info=$'\e[36m'; c_off=$'\e[0m'
step() { printf '%s==>%s %s\n' "$c_info" "$c_off" "$*"; }
warn() { printf '%s!!%s  %s\n' "$c_warn" "$c_off" "$*" >&2; }
ok()   { printf '%s✓%s   %s\n' "$c_ok" "$c_off" "$*"; }

# ---------------------------------------------------------------- Prüfungen
[[ $EUID -ne 0 ]] || { echo "Bitte als normaler Benutzer ausführen, nicht als root." >&2; exit 1; }
[[ -n "${DISPLAY:-}" ]] || { echo "Keine grafische Sitzung (DISPLAY fehlt). Bitte in der XFCE-Sitzung ausführen." >&2; exit 1; }
command -v xfconf-query >/dev/null || { echo "xfconf-query fehlt – läuft hier XFCE?" >&2; exit 1; }

PKGS=(xfce4-docklike-plugin xfce4-genmon-plugin xfce4-whiskermenu-plugin xfce4-pulseaudio-plugin
      python3-gi gir1.2-gtk-3.0 python3-pil python3-psutil python3-requests libheif1 libheif-plugin-libde265 x11-utils curl git xz-utils unzip xdg-user-dirs)
# Remote-Desktop (xrdp): Ton über PipeWire – Debian 13 liefert kein xrdp-Modul mehr für PulseAudio
if [[ -n "${XRDP_SESSION:-}" ]] || [[ -x /usr/sbin/xrdp ]]; then
  PKGS+=(pipewire-audio pipewire-module-xrdp)
fi
missing=()
for p in "${PKGS[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
if (( ${#missing[@]} )); then
  if (( DO_DEPS )); then
    step "Installiere fehlende Pakete: ${missing[*]}"
    sudo apt-get install -y "${missing[@]}"
  else
    warn "Fehlende Pakete: ${missing[*]}"
    warn "Nachinstallieren mit: sudo apt install ${missing[*]}   (oder ./install.sh --deps)"
    [[ " ${missing[*]} " == *" python3-gi "* || " ${missing[*]} " == *" curl "* ]] && exit 1
  fi
fi

# ---------------------------------------------------------------- Sicherung
step "Sichere aktuelle Konfiguration nach $BACKUP"
mkdir -p "$BACKUP"
[[ -d "$CONF/xfce4" ]] && cp -a "$CONF/xfce4" "$BACKUP/xfce4"
[[ -f "$CONF/gtk-3.0/gtk.css" ]] && cp -a "$CONF/gtk-3.0/gtk.css" "$BACKUP/gtk.css"
[[ -f "$HOME/.bashrc" ]] && cp -a "$HOME/.bashrc" "$BACKUP/bashrc"
echo "$BACKUP" > "$CONF/goldengate-last-backup"
ok "Sicherung angelegt"

# ---------------------------------------------------------------- Themes laden
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
fetch() { curl -fsSL --retry 2 -o "$2" "$1"; }

if (( DO_THEMES )); then
  mkdir -p "$HOME/.themes" "$HOME/.icons" "$SHARE/fonts/Inter"

  step "Lade MacTahoe GTK-/xfwm4-Theme (vinceliuice/MacTahoe-gtk-theme, GPL-3.0)"
  git clone -q --depth 1 --filter=blob:none --sparse \
      https://github.com/vinceliuice/MacTahoe-gtk-theme.git "$TMP/gtk"
  git -C "$TMP/gtk" sparse-checkout set --no-cone \
      /release/MacTahoe-Dark.tar.xz /src/assets/xfwm4/assets-Dark-xhdpi /src/assets/xfwm4/assets-Dark-hdpi /src/main/xfwm4
  rm -rf "$HOME/.themes/MacTahoe-Dark" "$HOME/.themes/MacTahoe-Dark-hdpi" "$HOME/.themes/MacTahoe-Dark-xhdpi"
  tar -xJf "$TMP/gtk/release/MacTahoe-Dark.tar.xz" -C "$HOME/.themes"
  for v in hdpi xhdpi; do
    mkdir -p "$HOME/.themes/MacTahoe-Dark-$v/xfwm4"
    cp "$TMP/gtk/src/assets/xfwm4/assets-Dark-$v/"*.png "$HOME/.themes/MacTahoe-Dark-$v/xfwm4/"
    cp "$TMP/gtk/src/main/xfwm4/themerc-Dark" "$HOME/.themes/MacTahoe-Dark-$v/xfwm4/themerc"
  done
  ok "MacTahoe-Dark installiert"

  step "Lade MacTahoe-Icons (vinceliuice/MacTahoe-icon-theme, GPL-3.0)"
  git clone -q --depth 1 https://github.com/vinceliuice/MacTahoe-icon-theme.git "$TMP/icons"
  bash "$TMP/icons/install.sh" -d "$HOME/.icons" >/dev/null
  ok "MacTahoe-Icons installiert"

  step "Lade macOS-Cursor (ful1e5/apple_cursor, GPL-3.0)"
  fetch https://github.com/ful1e5/apple_cursor/releases/download/v2.0.1/macOS.tar.xz "$TMP/cursor.tar.xz"
  rm -rf "$HOME/.icons/macOS"
  tar -xJf "$TMP/cursor.tar.xz" -C "$HOME/.icons" macOS
  ok "Cursor installiert"

  step "Lade Schrift Inter (rsms/inter, OFL-1.1)"
  fetch https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip "$TMP/inter.zip"
  unzip -qo "$TMP/inter.zip" 'InterVariable*.ttf' -d "$SHARE/fonts/Inter"
  fc-cache -f "$SHARE/fonts" >/dev/null 2>&1 || true
  ok "Inter installiert"
fi

# ---------------------------------------------------------------- eigene Dateien
step "Installiere GoldenGateXFCE-Programme nach $GG"
mkdir -p "$GG/wallpapers" "$SHARE/applications" "$SHARE/icons/hicolor/scalable/apps" "$CONF/autostart" \
         "$(xdg-user-dir PICTURES 2>/dev/null || echo "$HOME/Pictures")/GoldenGate"
install -m 755 "$REPO"/bin/{spotlight.py,launchpad.py,launchpad-toggle,taskmanager.py,controlcenter.py,controlcenter-toggle,active-app,dynamic-wallpaper,dock-position,welcome,welcome-banner} "$GG/"
install -m 644 "$REPO/bin/goldengate_wall.py" "$GG/"
install -m 755 "$REPO/bin/desktop_bg.py" "$GG/"
install -m 644 "$REPO"/assets/wallpapers/*.jpg "$GG/wallpapers/"
install -m 644 "$REPO"/assets/icons/{goldengate-logo,goldengate-controlcenter}.svg "$SHARE/icons/hicolor/scalable/apps/"
gtk-update-icon-cache -q "$SHARE/icons/hicolor" 2>/dev/null || true

desktop() { # desktop <datei> <Name> <Exec> <Icon> <Kommentar> [WMClass]
  cat > "$SHARE/applications/$1" <<EOF
[Desktop Entry]
Type=Application
Name=$2
Comment=$5
Exec=$3
Icon=$4
${6:+StartupWMClass=$6}
Categories=Utility;
X-GoldenGateXFCE=true
EOF
}
desktop spotlight.desktop "Spotlight" "python3 -I $GG/spotlight.py" org.xfce.appfinder \
        "Programme suchen, rechnen, im Web suchen" spotlight
desktop launchpad.desktop "Launchpad" "$GG/launchpad-toggle" view-app-grid \
        "Alle Programme anzeigen" launchpad
desktop controlcenter.desktop "Kontrollzentrum" "$GG/controlcenter-toggle" goldengate-controlcenter \
        "Helligkeit, Ton, Netzwerk und Hintergrund hell/dunkel" controlcenter
desktop taskmanager.desktop "Aktivitätsanzeige" "python3 -I $GG/taskmanager.py" utilities-system-monitor \
        "CPU, Arbeitsspeicher, Datenträger, Netzwerk und GPU überwachen" taskmanager
# Thunar als „Finder“ mit Finder-Icon
if [[ -f /usr/share/applications/thunar.desktop ]]; then
  sed -e 's/^Icon=.*/Icon=system-file-manager/' -e 's/^Name=.*/Name=Finder/' \
      /usr/share/applications/thunar.desktop > "$SHARE/applications/thunar.desktop"
  echo "X-GoldenGateXFCE=true" >> "$SHARE/applications/thunar.desktop"
fi
cat > "$CONF/autostart/goldengate-wallpaper.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=GoldenGateXFCE – dynamisches Wallpaper
Exec=$GG/dynamic-wallpaper
X-GNOME-Autostart-enabled=true
EOF
cat > "$CONF/autostart/goldengate-dock.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=GoldenGateXFCE – Dock-Position
Exec=$GG/dock-position
X-GNOME-Autostart-enabled=true
EOF
cat > "$CONF/autostart/goldengate-launchpad.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=GoldenGateXFCE – Launchpad-Dienst
Exec=python3 -I $GG/launchpad.py --daemon
X-GNOME-Autostart-enabled=true
EOF
# Hintergrund bei sehr breiten Mehrschirm-Sitzungen (> 8192 px), in denen xfdesktop nichts zeichnet
cat > "$CONF/autostart/goldengate-desktop-bg.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=GoldenGateXFCE – Hintergrund (Mehrschirm)
Exec=sh -c "sleep 3; exec python3 -I $GG/desktop_bg.py"
X-GNOME-Autostart-enabled=true
EOF
cat > "$CONF/autostart/goldengate-controlcenter.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=GoldenGateXFCE – Kontrollzentrum-Dienst
Exec=python3 -I $GG/controlcenter.py --daemon
X-GNOME-Autostart-enabled=true
EOF
pkill -u "$USER" -f "$GG/launchpad.py" 2>/dev/null || true
setsid -f python3 -I "$GG/launchpad.py" --daemon >/dev/null 2>&1
pkill -u "$USER" -f "$GG/controlcenter.py" 2>/dev/null || true
setsid -f python3 -I "$GG/controlcenter.py" --daemon >/dev/null 2>&1
update-desktop-database -q "$SHARE/applications" 2>/dev/null || true

# ---------------------------------------------------------------- Desktop-Widgets
step "Installiere Desktop-Widgets"
install -m 755 "$REPO"/widgets/{pve_widget.py,app_widget.py} "$GG/"
mkdir -p "$CONF/pve-widget" "$CONF/goldengate"
install -m 644 "$REPO/config/pve-widget.ini.example" "$CONF/pve-widget/config.ini.example"
cat > "$CONF/autostart/goldengate-app-widget.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=GoldenGateXFCE – App-Ablage (Widget)
Exec=sh -c "sleep 7; exec python3 -I $GG/app_widget.py"
X-GNOME-Autostart-enabled=true
X-GoldenGateXFCE=true
EOF
if [[ -f "$CONF/pve-widget/config.ini" ]]; then
  cat > "$CONF/autostart/goldengate-pve-widget.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=GoldenGateXFCE – Proxmox-Widgets
Exec=sh -c "sleep 5; exec python3 -I $GG/pve_widget.py"
X-GNOME-Autostart-enabled=true
X-GoldenGateXFCE=true
EOF
  ok "Proxmox-Widgets aktiv (Konfiguration gefunden)"
else
  ok "Proxmox-Widgets: Vorlage liegt in $CONF/pve-widget/config.ini.example – als config.ini kopieren und install.sh erneut starten"
fi
pkill -u "$USER" -f "$GG/app_widget.py" 2>/dev/null || true
setsid -f python3 -I "$GG/app_widget.py" >/dev/null 2>&1

# ---------------------------------------------------------------- Desktopsymbole ein/aus
step "Rechtsklickmenü des Desktops: „Desktopsymbole ein-/ausblenden“"
install -m 755 "$REPO/bin/desktop-icons-toggle" "$GG/"
# Thunar-Aktion (erscheint auch im Rechtsklickmenü des Desktops); eindeutige ID für Updates/Deinstallation
mkdir -p "$CONF/Thunar"
python3 -I - "$CONF/Thunar/uca.xml" "$GG/desktop-icons-toggle" <<'PY'
import os, re, sys
p, cmd = sys.argv[1], sys.argv[2]
s = open(p).read() if os.path.exists(p) else '<?xml version="1.0" encoding="UTF-8"?>\n<actions>\n</actions>\n'
s = re.sub(r"<action>(?:(?!</action>).)*?<unique-id>goldengate-desktop-icons</unique-id>.*?</action>\n?", "", s, flags=re.S)
act = f"""<action>
\t<icon>user-desktop</icon>
\t<name>Desktopsymbole ein-/ausblenden</name>
\t<submenu></submenu>
\t<unique-id>goldengate-desktop-icons</unique-id>
\t<command>{cmd} toggle</command>
\t<description>Symbole auf dem Schreibtisch ein- oder ausblenden</description>
\t<range></range>
\t<patterns>*</patterns>
\t<directories/>
</action>
"""
open(p, "w").write(s.replace("</actions>", act + "</actions>"))
PY
ok "Rechtsklick auf den Desktop → „Desktopsymbole ein-/ausblenden“"
ok "Programme installiert"

# ---------------------------------------------------------------- Aussehen
step "Wende Theme, Icons, Cursor und Schrift an"
xq() { xfconf-query "$@" 2>/dev/null || xfconf-query "$@" --create 2>/dev/null || true; }
set_s() { xfconf-query -c "$1" -p "$2" -n -t string -s "$3" 2>/dev/null || xfconf-query -c "$1" -p "$2" -s "$3"; }
set_i() { xfconf-query -c "$1" -p "$2" -n -t int    -s "$3" 2>/dev/null || xfconf-query -c "$1" -p "$2" -s "$3"; }
set_u() { xfconf-query -c "$1" -p "$2" -n -t uint   -s "$3" 2>/dev/null || xfconf-query -c "$1" -p "$2" -s "$3"; }
set_b() { xfconf-query -c "$1" -p "$2" -n -t bool   -s "$3" 2>/dev/null || xfconf-query -c "$1" -p "$2" -s "$3"; }

scale=$(xfconf-query -c xsettings -p /Gdk/WindowScalingFactor 2>/dev/null || echo 1)
case "$scale" in 2) wm_theme=MacTahoe-Dark-xhdpi ;; *) wm_theme=MacTahoe-Dark ;; esac

set_s xsettings /Net/ThemeName MacTahoe-Dark
set_s xsettings /Net/IconThemeName MacTahoe-dark
set_s xsettings /Gtk/CursorThemeName macOS
set_i xsettings /Gtk/CursorThemeSize 32
set_s xsettings /Gtk/FontName "Inter 10"
set_i xsettings /Xft/Antialias 1
set_i xsettings /Xft/Hinting 1
set_s xsettings /Xft/HintStyle hintslight
set_s xfwm4 /general/theme "$wm_theme"
set_s xfwm4 /general/title_font "Inter Semi-Bold 10"
set_s xfwm4 /general/title_alignment center
set_s xfwm4 /general/button_layout "CHM|"
set_b xfwm4 /general/use_compositing true
set_b xfwm4 /general/show_dock_shadow false
# Per xrdp bestimmt der RDP-Client die Auflösung; gespeicherte Anzeigeprofile würden sie bei
# jeder Verbindung überschreiben (zu kleines/großes Bild, schwarze Ränder)
if [[ -n "${XRDP_SESSION:-}" ]]; then
  xfconf-query -c displays -p /AutoEnableProfiles -n -t int -s 0
fi
# Fensterschatten aus: spart viel Compositing-Arbeit, v. a. per Remote-Desktop
set_b xfwm4 /general/show_frame_shadow false
set_b xfwm4 /general/show_popup_shadow false

# GTK-CSS-Block (Menüleiste/Dock) einsetzen bzw. ersetzen
mkdir -p "$CONF/gtk-3.0"; touch "$CONF/gtk-3.0/gtk.css"
sed -i '/>>> GoldenGateXFCE >>>/,/<<< GoldenGateXFCE <<</d' "$CONF/gtk-3.0/gtk.css"
cat "$REPO/config/gtk.css" >> "$CONF/gtk-3.0/gtk.css"

# Terminal
for kv in "font-use-system bool false" "color-use-theme bool false" "misc-menubar-default bool false" \
          "misc-cursor-blinks bool true" "color-cursor-use-default bool false"; do
  set -- $kv; set_b xfce4-terminal "/$1" "$3"
done
set_s xfce4-terminal /font-name "DejaVu Sans Mono 11"
set_s xfce4-terminal /color-foreground "#d8dee9"
set_s xfce4-terminal /color-background "#161925"
set_s xfce4-terminal /color-cursor "#8fbcbb"
set_s xfce4-terminal /color-palette "#2e3440;#e06c75;#98c379;#e5c07b;#61afef;#c678dd;#56b6c2;#d8dee9;#4c566a;#ef7f88;#a9d68a;#f0cf8a;#7cc0f5;#d79ae8;#6fcad5;#eceff4"
set_s xfce4-terminal /scrolling-bar TERMINAL_SCROLLBAR_NONE
set_s xfce4-terminal /misc-cursor-shape TERMINAL_CURSOR_SHAPE_IBEAM

# Tastenkürzel
set_s xfce4-keyboard-shortcuts "/commands/custom/<Super>space" "python3 -I $GG/spotlight.py"
set_s xfce4-keyboard-shortcuts "/commands/custom/<Super>a"     "$GG/launchpad-toggle"
set_s xfce4-keyboard-shortcuts "/commands/custom/<Primary><Shift>Escape" "python3 -I $GG/taskmanager.py"
ok "Aussehen angewendet"

# ---------------------------------------------------------------- Wallpaper
step "Setze Wallpaper"
wp="$GG/wallpapers/golden-gate.jpg"
nws=$(xfconf-query -c xfwm4 -p /general/workspace_count 2>/dev/null || echo 4)
mons=$(xrandr --listmonitors 2>/dev/null | awk 'NR>1{print $NF}')
# xfdesktop benennt Monitore teils anders (z. B. „X11-1“ unter xrdp) – alle Varianten setzen
for m in $mons X11-1 $(xfconf-query -c xfce4-desktop -l 2>/dev/null | sed -n 's#^/backdrop/screen0/monitor\([^/]*\)/.*#\1#p' | sort -u); do
  for ((w = 0; w < nws; w++)); do
    base="/backdrop/screen0/monitor$m/workspace$w"
    set_s xfce4-desktop "$base/last-image" "$wp"
    set_i xfce4-desktop "$base/image-style" 5
    set_i xfce4-desktop "$base/color-style" 0
  done
done
pkill -u "$USER" -f "$GG/dynamic-wallpaper" 2>/dev/null || true
setsid -f "$GG/dynamic-wallpaper" >/dev/null 2>&1
ok "Wallpaper gesetzt (dynamisch Tag/Nacht)"

# ---------------------------------------------------------------- Panels
step "Baue Menüleiste und Dock neu auf"
have_docklike=0
[[ -f /usr/lib/x86_64-linux-gnu/xfce4/panel/plugins/libdocklike.so || \
   -n "$(find /usr/lib* -path '*xfce4/panel/plugins/libdocklike.so' -print -quit 2>/dev/null)" ]] && have_docklike=1
(( have_docklike )) || warn "xfce4-docklike-plugin fehlt – das Dock nutzt ersatzweise Starter + Fensterliste."

xfce4-panel --quit 2>/dev/null || true
for _ in 1 2 3 4 5 6 7 8 9 10; do pgrep -u "$USER" -x xfce4-panel >/dev/null || break; sleep 0.5; done
xfconf-query -c xfce4-panel -p / -r -R 2>/dev/null || true
rm -rf "$CONF/xfce4/panel"; mkdir -p "$CONF/xfce4/panel/launcher-6"

P=xfce4-panel
set_i $P /configver 2
xfconf-query -c $P -p /panels -n --force-array -t int -s 1 -t int -s 2
set_b $P /panels/dark-mode true
# Menüleiste oben: Logo-Menü | aktive App | … | Tray | Lautstärke | Suche | Uhr
set_s $P /panels/panel-1/position "p=6;x=0;y=0"
set_u $P /panels/panel-1/length 100
set_s $P /panels/panel-1/output-name Primary
set_b $P /panels/panel-1/position-locked true
set_u $P /panels/panel-1/size 26
set_u $P /panels/panel-1/icon-size 0
set_u $P /panels/panel-1/background-style 1
xfconf-query -c $P -p /panels/panel-1/background-rgba -n --force-array -t double -s 0 -t double -s 0 -t double -s 0 -t double -s 0
xfconf-query -c $P -p /panels/panel-1/plugin-ids -n --force-array -t int -s 1 -t int -s 2 -t int -s 3 -t int -s 4 -t int -s 5 -t int -s 6 -t int -s 30 -t int -s 7
set_s $P /plugins/plugin-1 whiskermenu
set_s $P /plugins/plugin-1/button-icon goldengate-logo
set_b $P /plugins/plugin-1/show-button-title false
for c in logout lockscreen shutdown restart; do set_b $P /plugins/plugin-1/show-command-$c true; done
set_s $P /plugins/plugin-2 genmon
cat > "$CONF/xfce4/panel/genmon-2.rc" <<EOF
Command=$GG/active-app
UseLabel=0
Text=
UpdatePeriod=500
Font=Inter 10
EOF
set_s $P /plugins/plugin-3 separator
set_b $P /plugins/plugin-3/expand true
set_u $P /plugins/plugin-3/style 0
set_s $P /plugins/plugin-4 systray
set_b $P /plugins/plugin-4/square-icons true
set_s $P /plugins/plugin-5 pulseaudio
set_s $P /plugins/plugin-6 launcher
sed 's/^Icon=.*/Icon=system-search-symbolic/' "$SHARE/applications/spotlight.desktop" > "$CONF/xfce4/panel/launcher-6/spotlight.desktop"
xfconf-query -c $P -p /plugins/plugin-6/items -n --force-array -t string -s spotlight.desktop
set_s $P /plugins/plugin-30 launcher
mkdir -p "$CONF/xfce4/panel/launcher-30"
grep -v '^NoDisplay' "$SHARE/applications/controlcenter.desktop" > "$CONF/xfce4/panel/launcher-30/controlcenter.desktop"
xfconf-query -c $P -p /plugins/plugin-30/items -n --force-array -t string -s controlcenter.desktop
set_s $P /plugins/plugin-7 clock
set_u $P /plugins/plugin-7/mode 2
set_u $P /plugins/plugin-7/digital-layout 3
set_s $P /plugins/plugin-7/digital-time-format "%a. %-d. %b.  %H:%M"
set_s $P /plugins/plugin-7/digital-time-font "Inter Medium 10"

# Dock unten
set_s $P /panels/panel-2/position "p=10;x=0;y=0"
set_u $P /panels/panel-2/length 1
set_s $P /panels/panel-2/output-name Primary
set_b $P /panels/panel-2/position-locked true
set_u $P /panels/panel-2/icon-size 0
set_u $P /panels/panel-2/autohide-behavior 0
set_u $P /panels/panel-2/background-style 1
if (( have_docklike )); then
  # Dock ohne Hintergrund: nur die App-Symbole
  set_u $P /panels/panel-2/size 64
  xfconf-query -c $P -p /panels/panel-2/background-rgba -n --force-array -t double -s 0 -t double -s 0 -t double -s 0 -t double -s 0
  xfconf-query -c $P -p /panels/panel-2/plugin-ids -n --force-array -t int -s 8
  set_s $P /plugins/plugin-8 docklike
  cp "$REPO/config/docklike.rc" "$CONF/xfce4/panel/docklike-8.rc"
else
  set_u $P /panels/panel-2/size 50
  xfconf-query -c $P -p /panels/panel-2/background-rgba -n --force-array -t double -s 0.16 -t double -s 0.16 -t double -s 0.20 -t double -s 0.42
  ids=(); n=8
  for app in thunar launchpad firefox-esr xfce4-terminal spotlight taskmanager; do
    f=""; for d in "$SHARE/applications" /usr/share/applications; do [[ -f "$d/$app.desktop" ]] && { f="$d/$app.desktop"; break; }; done
    [[ -n $f ]] || continue
    mkdir -p "$CONF/xfce4/panel/launcher-$n"; cp "$f" "$CONF/xfce4/panel/launcher-$n/$app.desktop"
    set_s $P /plugins/plugin-$n launcher
    xfconf-query -c $P -p /plugins/plugin-$n/items -n --force-array -t string -s "$app.desktop"
    ids+=(-t int -s $n); n=$((n + 1))
  done
  set_s $P /plugins/plugin-$n tasklist
  set_b $P /plugins/plugin-$n/show-labels false
  set_b $P /plugins/plugin-$n/flat-buttons true
  ids+=(-t int -s $n)
  xfconf-query -c $P -p /panels/panel-2/plugin-ids -n --force-array "${ids[@]}"
fi
setsid -f xfce4-panel >/dev/null 2>&1
# Dock schwebt mit Abstand zum unteren Rand; dock-position führt es bei Auflösungswechseln nach
pkill -u "$USER" -f "$GG/dock-position" 2>/dev/null || true
setsid -f "$GG/dock-position" >/dev/null 2>&1
ok "Menüleiste und Dock aufgebaut"

# ---------------------------------------------------------------- SSH-Begrüßung (optional)
if (( DO_WELCOME )); then
  step "Trage SSH-Begrüßung in ~/.bashrc ein"
  sed -i '/>>> GoldenGateXFCE welcome >>>/,/<<< GoldenGateXFCE welcome <<</d' "$HOME/.bashrc"
  cat >> "$HOME/.bashrc" <<EOF
# >>> GoldenGateXFCE welcome >>>
if [ -n "\$SSH_TTY" ] && [ -z "\$TMUX" ] && [ -z "\$__WELCOME_SHOWN" ] && [ -x "$GG/welcome" ]; then
  export __WELCOME_SHOWN=1; "$GG/welcome"
fi
# <<< GoldenGateXFCE welcome <<<
EOF
  ok "SSH-Begrüßung aktiv (gilt ab dem nächsten SSH-Login)"
fi

echo
ok "Fertig. Sicherung: $BACKUP   –   Rückgängig: ./uninstall.sh"
echo "    Tipp: Dynamisches macOS-Wallpaper (.heic) übernehmen:"
echo "          $GG/dynamic-wallpaper --import ~/Downloads/Datei.heic"
