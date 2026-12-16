#!/bin/sh
set -eu
# This is the only command allowed by the SSH key. Never evaluate caller input.
printf '%s' "$SSH_ORIGINAL_COMMAND" | /usr/bin/sudo -n /usr/local/sbin/ygqa-rollout
