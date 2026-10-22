#!/bin/sh
# Online SQLite backup plus a snapshot of the uploaded files.
#
# sqlite3's backup API copies a database while the service keeps writing, so
# backups never need downtime and never capture a half-written WAL.  The files
# directory is hardlinked (immutable once an upload completes), so a snapshot
# costs almost nothing until the source file changes or is deleted.
#
# Environment:
#   STARFIELD_DATABASE     database to copy   (/var/lib/starfield/starfield.sqlite3)
#   STARFIELD_BACKUP_DIR   destination        (/var/backups/starfield)
#   STARFIELD_BACKUP_KEEP  copies to keep     (7)
#   STARFIELD_PYTHON       interpreter        (/opt/starfield/venv/bin/python)
set -eu

DB=${STARFIELD_DATABASE:-/var/lib/starfield/starfield.sqlite3}
DEST=${STARFIELD_BACKUP_DIR:-/var/backups/starfield}
KEEP=${STARFIELD_BACKUP_KEEP:-7}
PY=${STARFIELD_PYTHON:-/opt/starfield/venv/bin/python}

if [ ! -f "$DB" ]; then
    echo "backup: no database at $DB" >&2
    exit 1
fi

stamp=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$DEST"
out="$DEST/starfield-$stamp.sqlite3"

"$PY" - "$DB" "$out" <<'PY'
import sqlite3
import sys

source = sqlite3.connect(sys.argv[1])
target = sqlite3.connect(sys.argv[2])
try:
    with target:
        source.backup(target)
finally:
    target.close()
    source.close()
PY
# The copy inherits the umask of the timer, but be explicit: backups contain
# password hashes and session tokens.
chmod 0600 "$out"
echo "backup: $out"

files="$(dirname "$DB")/files"
if [ -d "$files" ]; then
    snap="$DEST/files-$stamp"
    cp -al "$files" "$snap" 2>/dev/null || cp -a "$files" "$snap"
    echo "backup: $snap"
fi

prune() {
    # shellcheck disable=SC2012  # names are ours and contain no whitespace
    ls -1dt "$DEST"/$1 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old; do
        rm -rf -- "$old"
        echo "backup: pruned $old"
    done
}
prune 'starfield-*.sqlite3'
prune 'files-*'
