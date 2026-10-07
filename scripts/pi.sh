#!/bin/sh
set -eu
# Tailscale keeps this address stable when the Pi changes local networks.
exec ssh -o BatchMode=yes -o StrictHostKeyChecking=yes \
    -o HostKeyAlias=archivist.local -o ConnectTimeout=10 \
    vertis@100.108.235.125 "$@"
