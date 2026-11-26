#!/usr/bin/env bash
#
# Ставит расписание (launchd, пользовательские агенты macOS):
#   ru.vkrb.backup  — каждый день в 04:00: scripts/backup_db.sh  (база + картинки)
#   ru.vkrb.verify  — по воскресеньям в 05:00: scripts/verify_backup.sh (восстановление во временную БД)
# Пропущенное из-за сна/выключения задание launchd выполняет при следующем пробуждении. Ошибки показываются
# уведомлением macOS и пишутся в $BACKUP_DIR/backup.log и verify.log.
#
# Скрипты копируются в ~/.local/share/vkrb-backup: launchd-задания не имеют доступа к ~/Desktop и ~/Documents
# (защита TCC), поэтому запускать их из репозитория нельзя. После правок скриптов повторите установку.
#
#   scripts/install_backup_schedule.sh            установить / обновить
#   scripts/install_backup_schedule.sh --remove   убрать расписание (копии и скрипты остаются)
#
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$HOME/.local/share/vkrb-backup"
AGENTS="$HOME/Library/LaunchAgents"
BACKUP_DIR="${BACKUP_DIR:-$HOME/backups/vkrb}"
UID_NUM="$(id -u)"
LABELS=(ru.vkrb.backup ru.vkrb.verify)

unload() {
  for l in "${LABELS[@]}"; do launchctl bootout "gui/$UID_NUM/$l" >/dev/null 2>&1 || true; done
}

if [[ "${1:-}" == "--remove" ]]; then
  unload
  rm -f "$AGENTS"/ru.vkrb.backup.plist "$AGENTS"/ru.vkrb.verify.plist
  echo "расписание убрано (скрипты в $APP_DIR и копии в $BACKUP_DIR остались)"
  exit 0
fi

mkdir -p "$APP_DIR" "$AGENTS" "$BACKUP_DIR"
cp "$HERE/backup_db.sh" "$HERE/verify_backup.sh" "$HERE/minio_archive.py" "$APP_DIR/"
chmod +x "$APP_DIR/backup_db.sh" "$APP_DIR/verify_backup.sh"

DOCKER_DIR="$(dirname "$(command -v docker)")"
ENV_PATH="$DOCKER_DIR:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"

write_plist() {  # label script weekday-or-empty hour log
  local label="$1" script="$2" weekday="$3" hour="$4" log="$5" when
  if [[ -n "$weekday" ]]; then
    when="<dict><key>Weekday</key><integer>$weekday</integer><key>Hour</key><integer>$hour</integer><key>Minute</key><integer>0</integer></dict>"
  else
    when="<dict><key>Hour</key><integer>$hour</integer><key>Minute</key><integer>0</integer></dict>"
  fi
  cat > "$AGENTS/$label.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$APP_DIR/$script</string></array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$ENV_PATH</string>
    <key>NOTIFY</key><string>1</string>
    <key>BACKUP_DIR</key><string>$BACKUP_DIR</string>
  </dict>
  <key>StartCalendarInterval</key>$when
  <key>StandardOutPath</key><string>$BACKUP_DIR/$log</string>
  <key>StandardErrorPath</key><string>$BACKUP_DIR/$log</string>
</dict></plist>
PLIST
}

write_plist ru.vkrb.backup backup_db.sh "" 4 backup.log
write_plist ru.vkrb.verify verify_backup.sh 0 5 verify.log

unload
for l in "${LABELS[@]}"; do launchctl bootstrap "gui/$UID_NUM" "$AGENTS/$l.plist"; done
echo "расписание установлено: бэкап — ежедневно 04:00, проверка восстановления — воскресенье 05:00"
echo "запустить прямо сейчас: launchctl kickstart gui/$UID_NUM/ru.vkrb.backup   (журнал: $BACKUP_DIR/backup.log)"
