#!/usr/bin/env bash
# Stage the new gateway before interrupting the installed service.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Запустите от root: sudo ./deploy/update.sh" >&2
  exit 1
fi

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST=/opt/sim7600-gateway
SERVICE=sim7600-gateway.service
UNIT=/etc/systemd/system/$SERVICE
RULE=/etc/udev/rules.d/99-sim7600.rules

if [ ! -x "$DEST/venv/bin/python" ] || [ ! -d "$DEST/sim7600_gateway" ]; then
  echo "Шлюз не установлен в $DEST. Используйте deploy/install.sh." >&2
  exit 1
fi

WORK="$(mktemp -d "$DEST/.update.XXXXXX")"
chmod 0755 "$WORK"
mkdir "$WORK/previous"
cp -r "$SRC/sim7600_gateway" "$WORK/"
python3 -m venv "$WORK/venv"
"$WORK/venv/bin/python" -m pip install -r "$SRC/requirements.txt"
(
  cd "$WORK"
  "$WORK/venv/bin/python" -c 'from sim7600_gateway.app import create_app'
)

for file in "$UNIT" "$RULE"; do
  if [ -e "$file" ]; then
    cp -p "$file" "$WORK/previous/"
  fi
done

was_active=0
if systemctl is-active --quiet "$SERVICE"; then
  was_active=1
fi

rollback() {
  local status=$?
  trap - EXIT
  if [ "$status" -eq 0 ]; then
    return
  fi
  set +e
  systemctl stop "$SERVICE"
  for name in sim7600_gateway venv; do
    if [ -e "$WORK/previous/$name" ] || [ -L "$WORK/previous/$name" ]; then
      if [ -e "$DEST/$name" ] || [ -L "$DEST/$name" ]; then
        mv -T "$DEST/$name" "$WORK/failed-$name"
      fi
      mv -T "$WORK/previous/$name" "$DEST/$name"
    fi
  done
  for file in "$UNIT" "$RULE"; do
    if [ -e "$WORK/previous/${file##*/}" ]; then
      install -m 0644 "$WORK/previous/${file##*/}" "$file"
    else
      rm -f -- "$file"
    fi
  done
  udevadm control --reload-rules
  systemctl daemon-reload
  if [ "$was_active" -eq 1 ]; then
    systemctl start "$SERVICE"
    if ! systemctl is-active --quiet "$SERVICE"; then
      echo "Не удалось запустить прежнюю версию. Проверьте journalctl -u $SERVICE." >&2
    fi
  fi
  echo "Обновление не применено. Резервные файлы в $WORK." >&2
  exit "$status"
}
trap rollback EXIT

systemctl stop "$SERVICE"
mv -T "$DEST/sim7600_gateway" "$WORK/previous/sim7600_gateway"
mv -T "$DEST/venv" "$WORK/previous/venv"
mv -T "$WORK/sim7600_gateway" "$DEST/sim7600_gateway"
ln -s "$WORK/venv" "$DEST/venv"

install -m 0644 "$SRC/deploy/sim7600-gateway.service" "$UNIT"
install -m 0644 "$SRC/deploy/99-sim7600.rules" "$RULE"
udevadm control --reload-rules
systemctl daemon-reload
systemctl start "$SERVICE"
pid="$(systemctl show -p MainPID --value "$SERVICE")"
sleep 2
systemctl is-active --quiet "$SERVICE"
test "$pid" -gt 0
test "$(systemctl show -p MainPID --value "$SERVICE")" = "$pid"
trap - EXIT

cp "$SRC/pyproject.toml" "$SRC/README.md" "$SRC/requirements.txt" "$DEST/"
echo "Шлюз обновлён. Предыдущая версия сохранена в $WORK/previous."
