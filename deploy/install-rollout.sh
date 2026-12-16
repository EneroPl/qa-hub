#!/bin/sh
# Run manually as root on a server with a working ygqa.service and Nginx.
# Supply an authorized public key as argument 1. This script is never run by CI.
set -eu
test "$(id -u)" = 0
test -r /etc/ygqa/production.env
test -r /opt/qa-hub/deploy/upstream.inc
grep -Eq '^ssh-ed25519 [a-zA-Z0-9+/=]+( [a-zA-Z0-9_-]+)?$' "$1"
test "$(wc -l < "$1")" = 1
ssh-keygen -lf "$1" >/dev/null
if ! id ygpublish >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/ygpublish --shell /bin/sh --user-group ygpublish
fi
test "$(getent passwd ygpublish | cut -d: -f6)" = /var/lib/ygpublish
install -d -m755 /var/lib/ygpublish /var/lib/ygpublish/.ssh /opt/qa-hub/slots
install -m755 rollout.py /usr/local/sbin/ygqa-rollout
install -m755 trigger.sh /usr/local/sbin/ygqa-trigger
install -m644 ygqa@.service /etc/systemd/system/ygqa@.service
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
printf 'ygpublish ALL=(root) NOPASSWD: /usr/local/sbin/ygqa-rollout ""\n' > "$tmp"
visudo -cf "$tmp"
install -m440 "$tmp" /etc/sudoers.d/ygqa-rollout
printf 'restrict,command="/usr/local/sbin/ygqa-trigger" %s\n' "$(cat "$1")" > "$tmp"
install -m644 "$tmp" /var/lib/ygpublish/.ssh/authorized_keys
systemctl daemon-reload
echo "Deployment key restricted to the main rollout command."
