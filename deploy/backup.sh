#!/bin/sh
# Online SQLite backup plus a snapshot of the uploaded files.
#
# sqlite3's backup API copies a database while the service keeps writing, so
# backups never need downtime and never capture a half-written WAL.  The files
# directory is hardlinked (immutable once an upload completes), so a snapshot
# costs almost nothing until the source file changes or is deleted.
#
# Every run writes a manifest next to the copy: the database checksum and the
# upload snapshot's file count and bytes.  "backup.sh --verify" re-reads the
# newest manifest, re-hashes the copy and runs PRAGMA integrity_check, which is
# what a restore rehearsal (or a cron alarm) should call.
#
# Environment:
#   STARFIELD_DATABASE       database to copy   (/var/lib/starfield/starfield.sqlite3)
#   STARFIELD_BACKUP_DIR     destination        (/var/backups/starfield)
#   STARFIELD_BACKUP_KEEP    copies to keep     (7)
#   STARFIELD_BACKUP_REMOTE  off-host copy       (unset = local only)
#                            A path without ":" is a plain directory (cp -a); a
#                            value with ":" is an rclone remote (rclone copy) or,
#                            when rclone is missing, an rsync destination.
#   STARFIELD_BACKUP_MIN_FREE_MB  free space the destination must keep (512)
#   STARFIELD_BACKUP_MAX_MB  total size of the kept snapshots (4096, 0 = no cap)
#   STARFIELD_PYTHON         interpreter        (/opt/starfield/venv/bin/python)
set -eu

DB=${STARFIELD_DATABASE:-/var/lib/starfield/starfield.sqlite3}
DEST=${STARFIELD_BACKUP_DIR:-/var/backups/starfield}
KEEP=${STARFIELD_BACKUP_KEEP:-7}
REMOTE=${STARFIELD_BACKUP_REMOTE:-}
MIN_FREE_KB=$(( ${STARFIELD_BACKUP_MIN_FREE_MB:-512} * 1024 ))
MAX_KB=$(( ${STARFIELD_BACKUP_MAX_MB:-4096} * 1024 ))
PY=${STARFIELD_PYTHON:-/opt/starfield/venv/bin/python}

database_hash() {
    "$PY" - "$1" <<'PY'
import hashlib
import sys

digest = hashlib.sha256()
with open(sys.argv[1], "rb") as handle:
    for chunk in iter(lambda: handle.read(1 << 20), b""):
        digest.update(chunk)
print(digest.hexdigest())
PY
}

tree_stat() {
    "$PY" - "$1" <<'PY'
import os
import sys

count = 0
total = 0
for base, _dirs, names in os.walk(sys.argv[1]):
    for name in names:
        path = os.path.join(base, name)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        count += 1
        total += os.path.getsize(path)
print("%d %d" % (count, total))
PY
}

# Names in $1 matching the glob $2, newest first.  Sorting happens in Python
# rather than in "ls -t": the script already needs the interpreter, and busybox
# or shimmed coreutils on some hosts ignore -t (the sandbox this was developed
# in does), which would make prune delete the copy it just wrote.
sorted_names() {
    [ -d "$1" ] || return 0
    "$PY" - "$1" "$2" <<'PY'
import fnmatch
import os
import sys

directory, pattern = sys.argv[1], sys.argv[2]
rows = []
for name in os.listdir(directory):
    if fnmatch.fnmatch(name, pattern):
        rows.append((os.path.getmtime(os.path.join(directory, name)), name))
rows.sort(reverse=True)
for _mtime, name in rows:
    print(name)
PY
}

verify() {
    newest_name=$(sorted_names "$DEST" 'starfield-*.manifest' | head -n 1 || true)
    newest=""
    [ -n "$newest_name" ] && newest="$DEST/$newest_name"
    if [ -z "$newest" ]; then
        echo "backup: no manifest in $DEST to verify" >&2
        exit 1
    fi
    db_name=$(sed -n 's/^database=//p' "$newest")
    want=$(sed -n 's/^database_sha256=//p' "$newest")
    copy="$DEST/$db_name"
    if [ ! -f "$copy" ]; then
        echo "backup: $db_name from $newest is missing" >&2
        exit 1
    fi
    got=$(database_hash "$copy")
    if [ "$got" != "$want" ]; then
        echo "backup: $copy does not match its manifest" >&2
        exit 1
    fi
    "$PY" - "$copy" <<'PY'
import sqlite3
import sys

database = sqlite3.connect(sys.argv[1])
try:
    result = database.execute("PRAGMA integrity_check").fetchone()[0]
finally:
    database.close()
if result != "ok":
    print("backup: integrity_check said %r" % (result,), file=sys.stderr)
    raise SystemExit(1)
PY
    files_name=$(sed -n 's/^files=//p' "$newest")
    if [ -n "$files_name" ]; then
        snapshot="$DEST/$files_name"
        if [ ! -d "$snapshot" ]; then
            echo "backup: $files_name from $newest is missing" >&2
            exit 1
        fi
        stats=$(tree_stat "$snapshot")
        count=${stats% *}
        bytes=${stats#* }
        if [ "$count" != "$(sed -n 's/^files_count=//p' "$newest")" ] ||
           [ "$bytes" != "$(sed -n 's/^files_bytes=//p' "$newest")" ]; then
            echo "backup: $snapshot does not match its manifest ($count files, $bytes bytes)" >&2
            exit 1
        fi
    fi
    echo "backup: verified $newest"
}

if [ "${1:-}" = "--verify" ]; then
    verify
    exit 0
fi

if [ ! -f "$DB" ]; then
    echo "backup: no database at $DB" >&2
    exit 1
fi

mkdir -p "$DEST"

# A backup that fills the disk takes the service down with it: SQLite cannot
# commit, uploads start answering 507 and readiness flips to "down".  Refuse
# to start unless the destination can hold the copy (2x the database: the
# snapshot plus WAL-sized headroom) and still keep the reserve the service
# runs on.
# Keep command substitution out of the arithmetic: some bash builds (Git Bash
# on Windows) keep the literal text instead of the number, and a backup script
# that dies on line 2 of the space check is not a backup.
DB_BYTES=$(wc -c < "$DB")
DB_KB=$(( DB_BYTES / 1024 + 1 ))
NEED_KB=$(( DB_KB * 2 + MIN_FREE_KB ))
FREE_KB=$(df -Pk "$DEST" 2>/dev/null | awk 'NR == 2 {print $4}')
if [ -n "${FREE_KB:-}" ] && [ "$FREE_KB" -lt "$NEED_KB" ]; then
    echo "backup: only ${FREE_KB} KiB free at $DEST, need about ${NEED_KB} KiB" >&2
    exit 1
fi

stamp=$(date -u +%Y%m%dT%H%M%SZ)
out="$DEST/starfield-$stamp.sqlite3"
manifest="$DEST/starfield-$stamp.manifest"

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

snap=""
count=0
bytes=0
files="$(dirname "$DB")/files"
if [ -d "$files" ]; then
    snap="$DEST/files-$stamp"
    # Create the snapshot directory first and copy its contents into it: some
    # cp implementations (MSYS) create files-<stamp>/files/ when the target
    # does not exist yet, which breaks verify and the restore layout.
    mkdir -p "$snap"
    cp -al "$files/." "$snap/" 2>/dev/null || cp -a "$files/." "$snap/"
    stats=$(tree_stat "$snap")
    count=${stats% *}
    bytes=${stats#* }
    echo "backup: $snap"
fi

{
    echo 'format=starfield-backup-v1'
    echo "stamp=$stamp"
    echo "database=$(basename "$out")"
    echo "database_sha256=$(database_hash "$out")"
    if [ -n "$snap" ]; then
        echo "files=$(basename "$snap")"
        echo "files_count=$count"
        echo "files_bytes=$bytes"
    fi
} > "$manifest"
chmod 0600 "$manifest"
echo "backup: $manifest"

push() {
    [ -n "$REMOTE" ] || return 0
    # "host:path" is a remote, a plain path is local.  A single letter followed
    # by a colon is a Windows drive (C:\...), not a host.
    is_remote=0
    case "$REMOTE" in
        [A-Za-z]:*) is_remote=0 ;;
        *:*) is_remote=1 ;;
    esac
    for path in "$out" "$manifest" "$snap"; do
        if [ -z "$path" ] || [ ! -e "$path" ]; then
            continue
        fi
        if [ "$is_remote" -eq 1 ]; then
            if command -v rclone >/dev/null 2>&1; then
                rclone copy --checksum --stats-one-line "$path" "$REMOTE"
            elif command -v rsync >/dev/null 2>&1; then
                rsync -a "$path" "$REMOTE/"
            else
                # Never report a successful backup that never left the box.
                echo "backup: no rclone or rsync to reach $REMOTE" >&2
                exit 1
            fi
        else
            mkdir -p "$REMOTE"
            cp -a "$path" "$REMOTE/"
        fi
    done
    echo "backup: copied to $REMOTE"
}

push

prune() {
    sorted_names "$DEST" "$1" | tail -n +$((KEEP + 1)) | while read -r name; do
        rm -rf -- "$DEST/$name"
        echo "backup: pruned $DEST/$name"
    done
}
prune 'starfield-*.sqlite3'
prune 'starfield-*.manifest'
prune 'files-*'

# Size, not only count: the database grows, so seven copies of a 200 MiB
# database are 1.4 GiB of the same disk the service writes to.  Snapshots are
# removed oldest-first as whole sets (database, manifest, uploads), and the
# newest set is always kept even when it alone is over budget.
prune_size() {
    [ "$MAX_KB" -gt 0 ] || return 0
    guard=0
    while [ "$guard" -lt 1000 ]; do
        guard=$((guard + 1))
        total=$(du -sk "$DEST" 2>/dev/null | awk 'NR == 1 {print $1}')
        [ -n "${total:-}" ] || return 0
        [ "$total" -le "$MAX_KB" ] && return 0
        names=$(sorted_names "$DEST" 'starfield-*.sqlite3')
        count=$(printf '%s\n' "$names" | grep -c . || true)
        [ "$count" -le 1 ] && return 0
        oldest=$(printf '%s\n' "$names" | tail -n 1)
        [ -n "$oldest" ] || return 0
        base=$oldest
        old_stamp=${base#starfield-}
        old_stamp=${old_stamp%.sqlite3}
        rm -rf -- "$DEST/starfield-$old_stamp.sqlite3" \
                 "$DEST/starfield-$old_stamp.manifest" \
                 "$DEST/files-$old_stamp"
        echo "backup: pruned snapshot $old_stamp (over ${MAX_KB} KiB)"
    done
}
prune_size
