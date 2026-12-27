#!/bin/sh
# Run by hand once: connects the hosted app to its Supabase database and creates the owner login.
# The database password is generated here, on this computer, and is never printed.
cd "$(dirname "$0")/../backend" || exit 1
PY=.venv/bin/python
REF=weefzdmmbhwpjztuiccx
REGION=eu-west-1

PW=$(openssl rand -hex 24) || exit 1
printf "alter role blackbull_app with login password '%s';" "$PW" | pbcopy
echo
echo "1) Open https://supabase.com/dashboard/project/$REF/sql/new"
echo "   Press Cmd+V, click Run, and wait for 'Success'."
printf "   Then press Enter here... "; read -r _

echo "Connecting..."
URL=""
for attempt in 1 2 3; do
  for n in 0 1; do
    try="postgresql://blackbull_app.$REF:$PW@aws-$n-$REGION.pooler.supabase.com:5432/postgres"
    if TRY="$try" $PY -c 'import os,psycopg; psycopg.connect(os.environ["TRY"], connect_timeout=10).close()' 2>/dev/null; then
      URL="$try"; break 2
    fi
  done
  sleep 5
done
[ -n "$URL" ] || { echo "Could not connect. Check that step 1 showed 'Success', then run this again."; exit 1; }
echo "Connected."

LOGINS=$(TRY="$URL" $PY -c 'import os,psycopg
with psycopg.connect(os.environ["TRY"]) as c:
    c.execute("select set_config(%s, %s, true)", ("app.bypass", "on"))
    print(c.execute("select count(*) from users").fetchone()[0])') || exit 1

if [ "$LOGINS" = "0" ]; then
  echo
  echo "2) Create your login for the website."
  printf "   Your email: "; read -r EMAIL
  DATABASE_URL="$URL" AUTH_MODE=local $PY -m app.cli create-gym --email "$EMAIL" || exit 1
else
  echo "A login already exists, so none was created."
fi

printf "%s" "$URL" | pbcopy
echo
echo "3) The database address is now on your clipboard. Open"
echo "   https://dashboard.render.com/web/srv-dcof39d9fdbs738iejt0/env"
echo "   Replace the DATABASE_URL value with Cmd+V, then save and deploy."
