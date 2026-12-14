#!/usr/bin/env bash
# GoldenGateXFCE entfernen und die vor der Installation gesicherte XFCE-Konfiguration wiederherstellen.
#   ./uninstall.sh            Programme entfernen, letzte Sicherung zurückspielen
#   ./uninstall.sh --themes   zusätzlich MacTahoe-Theme/-Icons, macOS-Cursor und Inter löschen
set -euo pipefail

SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
CONF="${XDG_CONFIG_HOME:-$HOME/.config}"
GG="$SHARE/goldengate"
RM_THEMES=0
[[ "${1:-}" == "--themes" ]] && RM_THEMES=1

echo "==> Beende Hintergrunddienste"
pkill -u "$USER" -f "$GG/dynamic-wallpaper" 2>/dev/null || true
pkill -u "$USER" -f "$GG/dock-position" 2>/dev/null || true
pkill -u "$USER" -f "$GG/launchpad.py" 2>/dev/null || true
pkill -u "$USER" -f "$GG/app_widget.py" 2>/dev/null || true
pkill -u "$USER" -f "$GG/controlcenter.py" 2>/dev/null || true
pkill -u "$USER" -f "$GG/desktop_bg.py" 2>/dev/null && { xfdesktop >/dev/null 2>&1 & } || true
pkill -u "$USER" -f "$GG/pve_widget.py" 2>/dev/null || true

# ausgeblendete Desktopsymbole wieder anzeigen und Thunar-Aktion entfernen
[[ -x "$GG/desktop-icons-toggle" ]] && "$GG/desktop-icons-toggle" show 2>/dev/null || true
if [[ -f "$CONF/Thunar/uca.xml" ]]; then
  python3 -I - "$CONF/Thunar/uca.xml" <<'PY'
import re, sys
p = sys.argv[1]; s = open(p).read()
open(p, "w").write(re.sub(r"<action>(?:(?!</action>).)*?<unique-id>goldengate-desktop-icons</unique-id>.*?</action>\n?", "", s, flags=re.S))
PY
fi

echo "==> Entferne Programme, Starter und Autostart-Einträge"
rm -f "$CONF/autostart/goldengate-wallpaper.desktop" "$CONF/autostart/goldengate-dock.desktop" "$CONF/autostart/goldengate-launchpad.desktop" \
      "$CONF/autostart/goldengate-app-widget.desktop" "$CONF/autostart/goldengate-pve-widget.desktop" \
      "$CONF/autostart/goldengate-controlcenter.desktop" \
      "$CONF/autostart/goldengate-desktop-bg.desktop"
for f in "$SHARE/applications/"*.desktop; do
  [[ -f $f ]] && grep -q '^X-GoldenGateXFCE=true' "$f" && rm -f "$f"
done
rm -f "$SHARE/icons/hicolor/scalable/apps/goldengate-logo.svg"
rm -rf "$GG"
[[ -f "$CONF/gtk-3.0/gtk.css" ]] && sed -i '/>>> GoldenGateXFCE >>>/,/<<< GoldenGateXFCE <<</d' "$CONF/gtk-3.0/gtk.css"
[[ -f "$HOME/.bashrc" ]] && sed -i '/>>> GoldenGateXFCE welcome >>>/,/<<< GoldenGateXFCE welcome <<</d' "$HOME/.bashrc"

if (( RM_THEMES )); then
  echo "==> Entferne Themes, Icons, Cursor und Schrift"
  rm -rf "$HOME/.themes/MacTahoe-Dark" "$HOME/.themes/MacTahoe-Dark-hdpi" "$HOME/.themes/MacTahoe-Dark-xhdpi" \
         "$HOME/.icons/MacTahoe" "$HOME/.icons/MacTahoe-dark" "$HOME/.icons/MacTahoe-light" \
         "$HOME/.icons/macOS" "$SHARE/fonts/Inter"
fi

backup=""
[[ -f "$CONF/goldengate-last-backup" ]] && backup="$(cat "$CONF/goldengate-last-backup")"
if [[ -n $backup && -d "$backup/xfce4" ]]; then
  echo "==> Stelle XFCE-Konfiguration aus $backup wieder her"
  xfce4-panel --quit 2>/dev/null || true
  rm -rf "$CONF/xfce4"
  cp -a "$backup/xfce4" "$CONF/xfce4"
  [[ -f "$backup/gtk.css" ]] && cp -a "$backup/gtk.css" "$CONF/gtk-3.0/gtk.css"
  rm -f "$CONF/goldengate-last-backup"
  echo
  echo "Fertig. Bitte einmal ab- und wieder anmelden, damit XFCE die alte Konfiguration vollständig lädt."
else
  echo "Keine Sicherung gefunden – XFCE-Einstellungen bleiben, wie sie sind."
fi
