#!/bin/bash
# purge-log-archives.sh: delete the DAILY log archives (logs/archive/<YYYYMMDD>.tar.gz) older
# than the retention window. Default: 30 days; the demo server's cron passes --days 14.
#
# THIS IS NOT archive-logs.sh. That script promises it deletes nothing, and on the main server
# logs/ is a retained dataset kept without limit; this one is for the public demo server, where
# crawlers and scrapers wrote 27 GB of request logs in one day (2026-12-13) on a 315 GB disk that
# also has to hold two copies of the database. There the daily archives of archive-logs.sh
# --daily are kept 14 days, then go (30 days until 2026-12-25: at 0.4 to 0.8 GB a day, that was
# 12 to 15 GB). A visitor's feedback must be analysed within those 14 days, while the log of its
# request still exists. The two scripts stay separate files with
# separate crons, as purge-uploads.sh explains for the same reason.
#
# WHAT IT DELETES, AND WHAT IT MUST NEVER REACH
#   deletes   <logs>/archive/<YYYYMMDD>.tar.gz whose date, read from the NAME, is older than
#             the window. The name is the day the requests were made; a file's mtime is the day
#             it was packed, which a re-run or a merge would move.
#   never     the monthly archives <YYYYMM>.tar.gz (six digits: the main server's dataset)
#   never     loose logs, run logs, anything outside archive/
#
# THE GUARD: a directory is only purged if its path ends in fastapi-text2sql/logs/archive.
#
# Usage:
#   ./purge-log-archives.sh                    # the shared dir, 30 days
#   ./purge-log-archives.sh --dry-run          # list what would go, delete nothing
#   ./purge-log-archives.sh --days 14 /path/to/fastapi-text2sql/logs/archive
#
# Cron on the demo server (daily, 04:40, after archive-logs.sh --daily at 04:10):
#   40 4 * * * sudo /home/debian/docker/fastapi-text2sql-ops/purge-log-archives.sh --days 14 \
#     >> /home/debian/docker/shared_data/fastapi-text2sql/logs/archive-run.log 2>&1

set -euo pipefail

days=30
dry=0
dir=/home/debian/docker/shared_data/fastapi-text2sql/logs/archive
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) dry=1 ;;
    --days) shift; days="$1" ;;
    *) dir="$1" ;;
  esac
  shift
done

[[ "$days" =~ ^[0-9]+$ ]] && [ "$days" -ge 1 ] || { echo "--days must be a whole number of days, at least 1" >&2; exit 1; }
case "${dir%/}" in
  */fastapi-text2sql/logs/archive) ;;
  *) echo "refusing $dir: only a fastapi-text2sql/logs/archive directory is purged" >&2; exit 1 ;;
esac
[ -d "$dir" ] || { echo "skip (no dir): $dir"; exit 0; }

cutoff=$(date -d "-$days days" +%Y%m%d)
count=0
for f in "$dir"/[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9].tar.gz; do
  [ -e "$f" ] || continue
  d=$(basename "$f" .tar.gz)
  [ "$d" -lt "$cutoff" ] || continue
  if [ "$dry" = 1 ]; then
    echo "would delete $f"
  else
    rm -f "$f"
  fi
  count=$((count + 1))
done
echo "$(date +%F_%T) $([ "$dry" = 1 ] && echo 'would delete' || echo 'deleted') $count daily archive(s) older than $cutoff in $dir"
