#!/usr/bin/env bash
# Back up the 405B-day outputs (Kirito 2026-11-23, DECISIONS D-2026-11-23-4): a tar.gz of SRC plus its SHA-256 in
# DEST, then a reminder to copy both off the laptop. data/405b/ is gitignored and the ONLY copy of the teacher data.
# Called at the end of scripts/405b_day.sh (dry run: SRC runs/405b_dryrun, DEST runs/405b_dryrun_backups).
#   scripts/backup_405b.sh [SRC=data/405b] [DEST=~/forge-mini-backups]
# Each call writes a new timestamped archive; nothing is overwritten or removed.
set -euo pipefail
cd "$(cd "$(dirname "$0")/.." && pwd)"
SRC="${1:-data/405b}"; DEST="${2:-$HOME/forge-mini-backups}"
[[ -d "$SRC" ]] || { echo "backup: $SRC missing, nothing to back up" >&2; exit 2; }
mkdir -p "$DEST"
NAME="forge-mini-$(basename "$SRC")-$(date +%Y%m%d-%H%M%S).tar.gz"
PART="$DEST/.$NAME.part"
# rc 1 = "file changed as we read it" (the day's log is still being written); anything above is a real failure
rc=0; tar -czf "$PART" --warning=no-file-changed -C "$(dirname "$SRC")" "$(basename "$SRC")" || rc=$?
[[ $rc -le 1 ]] || { echo "backup: tar failed (rc $rc); partial file left at $PART" >&2; exit 2; }
N=$(tar -tzf "$PART" | wc -l)                      # the archive reads back
mv "$PART" "$DEST/$NAME"
( cd "$DEST" && sha256sum "$NAME" > "$NAME.sha256" && sha256sum -c --quiet "$NAME.sha256" )
cat <<EOF
================================================================================
BACKUP WRITTEN: $DEST/$NAME ($(du -h "$DEST/$NAME" | cut -f1), $N entries)
        SHA-256: $DEST/$NAME.sha256 ($(cut -c1-16 "$DEST/$NAME.sha256")…)
REMINDER for Kirito: copy BOTH files OFF THE LAPTOP now (USB drive, another machine or cloud storage).
  $SRC is gitignored; until you copy it, the teacher data exists only on this laptop.
  Check the copy wherever it lands with:  sha256sum -c $NAME.sha256
================================================================================
EOF
