#!/bin/sh
# A guard for the initial Storytold import. It does not estimate arbitrary LFS data.
set -eu
minimum_kib=${ARCHIVUM_MIN_FREE_KIB:-104857600}
filesystem=${ARCHIVUM_STORAGE_PATH:-/var/lib/docker}
available_kib=$(df -Pk "$filesystem" | awk 'NR == 2 {print $4}')
if [ "$available_kib" -lt "$minimum_kib" ]; then
    echo "Archivum: need at least $minimum_kib KiB free on $filesystem; found $available_kib KiB. Import not started." >&2
    exit 1
fi
exec "$@"
