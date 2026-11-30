#!/bin/sh
# Start des WebApp-Containers (nginx:alpine): nginx laufen lassen und die Config beobachten.
# Ändert sich eine eingebundene default.conf, prüft dieses Skript sie und lädt nginx neu,
# ohne dass der Container neu startet. Eine fehlerhafte Config wird nicht übernommen.
CONF_DIR=/etc/nginx/conf.d
sum() { cat "$CONF_DIR"/*.conf 2>/dev/null | md5sum; }

nginx -g 'daemon off;' &
NGINX=$!
LAST="$(sum)"
trap 'kill -TERM $NGINX; wait $NGINX; exit 0' TERM INT

while kill -0 "$NGINX" 2>/dev/null; do
  sleep 5
  NOW="$(sum)"
  if [ "$NOW" != "$LAST" ]; then
    if nginx -t -q; then
      nginx -s reload && echo "plateful-webapp: Config neu geladen"
    else
      echo "plateful-webapp: neue Config fehlerhaft, bleibe bei der alten" >&2
    fi
    LAST="$NOW"
  fi
done
echo "plateful-webapp: nginx beendet" >&2
exit 1
