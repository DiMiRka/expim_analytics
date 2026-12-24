#!/bin/sh
# Спрашивает пароль сайта и записывает в .env только его хеш
set -eu
cd "$(dirname "$0")/.."

trap 'stty echo' EXIT
stty -echo
printf 'Пароль сайта, не короче 12 символов: '
IFS= read -r password
printf '\nЕщё раз: '
IFS= read -r again
printf '\n'

[ "$password" = "$again" ] || { echo 'Пароли не совпали, ничего не изменено'; exit 1; }
[ "${#password}" -ge 12 ] || { echo 'Пароль короче 12 символов, ничего не изменено'; exit 1; }

hash=$(printf '%s\n' "$password" | docker run --rm -i caddy:2-alpine caddy hash-password)

touch .env
chmod 600 .env
sed -i -e '/^SITE_PASSWORD_HASH=/d' -e '$a\' .env
printf "SITE_PASSWORD_HASH='%s'\n" "$hash" >> .env
echo 'Пароль сохранён, перезапустите проект: docker compose up -d --wait'
