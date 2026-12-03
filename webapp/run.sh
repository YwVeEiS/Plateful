#!/bin/sh
# Start of the web app container (nginx:alpine): run nginx and watch the config.
# If a mounted default.conf changes, this script checks it and reloads nginx
# without restarting the container. A broken config is not taken over.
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
      nginx -s reload && echo "plateful-webapp: config reloaded"
    else
      echo "plateful-webapp: new config is broken, keeping the old one" >&2
    fi
    LAST="$NOW"
  fi
done
echo "plateful-webapp: nginx ended" >&2
exit 1
