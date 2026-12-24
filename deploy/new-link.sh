#!/bin/sh
# Создаёт ссылку для входа без пароля. Прежняя ссылка перестаёт работать
set -eu
cd "$(dirname "$0")/.."

token=$(openssl rand -hex 16)

touch .env
chmod 600 .env
sed -i -e '/^SITE_LINK_TOKEN=/d' -e '$a\' .env
echo "SITE_LINK_TOKEN=$token" >> .env

echo "Ссылка: https://$(sed -n 's/^SITE_ADDRESS=//p' .env)/open/$token"
echo 'Чтобы она заработала, перезапустите проект: docker compose up -d --wait'
