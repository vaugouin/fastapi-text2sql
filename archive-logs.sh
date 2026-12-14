#!/bin/bash
# archive-logs.sh — compress past-month API logs into monthly tarballs.
#
# The logs/ folder is a retained usage & agent-behaviour dataset (see the README
# section "Why these logs are kept"). This script keeps the *live* directory
# small — so tools like the off-box mirror (%USERPROFILE%/Nestor/projets/t2s-backlog/topics/debian-migration/sync_vps_docker.py
# in the tmdb-front repo) don't choke listing tens of thousands of files —
# WITHOUT deleting any data: every past month's *.json files are packed into
# logs/archive/<YYYYMM>.tar.gz, the archive is verified, then the loose
# originals are removed. The CURRENT (and any future) month is left untouched so
# in-flight logging is never disturbed.
#
# The cron runs from ~/docker/fastapi-text2sql-ops since FASTAPI-TEXT2SQL-412: a clone that is
# no instance (no .env, never started, restart.sh refuses it), updated by git pull. An instance
# folder can then be added, renamed or retired without touching the crontab.
#
# ONE directory since FASTAPI-TEXT2SQL-276, where there used to be three. Blue, green
# and the third, colourless deployment each wrote into their own stack dir, because the
# docker run line mounted only the code, so the corpus was split in three. They now share
# /home/debian/docker/shared_data/fastapi-text2sql/logs, bind-mounted on /app/logs by
# restart.sh (both colours). That makes this script MORE critical, not less:
# one directory now fills at the rate of the three combined, and the precedent for letting
# it run unattended is recorded below.
#
# Idempotent / re-runnable: only files strictly older than the current month are
# touched; an existing monthly archive is merged with any stragglers.
#
# Usage:
#   ./archive-logs.sh [--daily] [LOGS_DIR ...]
# --daily packs each past DAY into logs/archive/<YYYYMMDD>.tar.gz instead of each past month,
# leaving today loose. It is for an instance whose logs grow by gigabytes a day: on the public
# demo server (pv8), crawlers made 452,000 requests on 2026-12-13, one JSON file of about 60 KB
# each, 27 GB in a day on a 315 GB disk, which a monthly pass would never have caught in time.
# Nothing is deleted there either; the day's files are only packed. Loose files already
# gzipped one by one (<name>.json.gz, done by hand on pv8 on 2026-12-14 to free space) are
# packed with the .json ones, in both modes.
#   cron on pv8 (daily, 04:10):
#   10 4 * * * sudo /home/debian/docker/fastapi-text2sql-ops/archive-logs.sh --daily \
#     >> /home/debian/docker/shared_data/fastapi-text2sql/logs/archive-run.log 2>&1
# With no args it processes the single shared log dir on the VPS (below).
# Run as the user that owns logs/ (or via sudo) so it can remove the originals.
#
# Cron (1st of each month, 03:30). Deleting a log file depends on write permission on the
# DIRECTORY, not on the file, which is why the restart scripts create the shared dir as
# debian rather than letting Docker create it root-owned. sudo is kept here as the safe
# default, for the case where that directory was created the other way:
#   30 3 1 * * sudo /home/debian/docker/fastapi-text2sql-ops/archive-logs.sh \
#     >> /home/debian/docker/shared_data/fastapi-text2sql/logs/archive-run.log 2>&1
#
# The log of the run sits in logs/, NOT in logs/archive/. The earlier version of this line
# redirected into logs/archive/archive.log and could never work: the shell opens the redirect
# target before executing the command, so on a machine where logs/archive/ did not exist yet
# cron failed with "No such file or directory" and the script never ran to create it. Found on
# 2026-08-21 on the blue deployment: no archive/ directory, 17 842 loose files, 616 MB. The
# missing executable bit (fixed in e5cb48b) was a second, independent reason it never ran.

set -euo pipefail

# One entry since the mutualisation. The loop below still takes a list, so the three
# retired stack dirs can be passed by hand if anything is ever found left in them.
DEFAULT_DIRS=(
  /home/debian/docker/shared_data/fastapi-text2sql/logs
)

prefix_len=6
if [ "${1:-}" = "--daily" ]; then
  prefix_len=8
  shift
fi

dirs=("$@")
if [ "${#dirs[@]}" -eq 0 ]; then
  dirs=("${DEFAULT_DIRS[@]}")
fi

# The current period (month, or day with --daily), as the file names write it (YYYYMMDD-...).
current_month=$(date +%Y%m%d | cut -c1-$prefix_len)

for logs_dir in "${dirs[@]}"; do
  if [ ! -d "$logs_dir" ]; then
    echo "skip (no dir): $logs_dir"
    continue
  fi
  archive_dir="$logs_dir/archive"
  mkdir -p "$archive_dir"

  # Distinct YYYYMM (or YYYYMMDD) prefixes among loose log files (names start YYYYMMDD-...).
  months=$(find "$logs_dir" -maxdepth 1 -type f \( -name '[0-9]*.json' -o -name '[0-9]*.json.gz' \) -printf '%f\n' \
             | cut -c1-$prefix_len | sort -u || true)

  for m in $months; do
    # Leave the current and any future month loose (numeric YYYYMM compare).
    [ "$m" -lt "$current_month" ] || continue

    arc="$archive_dir/${m}.tar.gz"
    filelist=$(mktemp)
    find "$logs_dir" -maxdepth 1 -type f \( -name "${m}*.json" -o -name "${m}*.json.gz" \) -printf '%f\0' > "$filelist"
    count=$(tr -cd '\0' < "$filelist" | wc -c)
    if [ "$count" -eq 0 ]; then
      rm -f "$filelist"
      continue
    fi

    if [ -f "$arc" ]; then
      # Merge stragglers into the existing archive (tar can't append to a .gz).
      tmptar="$archive_dir/${m}.tar"
      rm -f "$tmptar"
      gzip -dc "$arc" > "$tmptar"
      tar -rf "$tmptar" -C "$logs_dir" --null --no-recursion -T "$filelist"
      gzip -f "$tmptar"            # -> ${m}.tar.gz (replaces $arc)
    else
      tar -czf "$arc" -C "$logs_dir" --null --no-recursion -T "$filelist"
    fi

    # Only delete the loose originals once the archive is verified readable.
    if gzip -t "$arc"; then
      ( cd "$logs_dir" && xargs -0 -a "$filelist" rm -f )
      echo "$(date +%F_%T) archived $count file(s) -> $arc"
    else
      echo "$(date +%F_%T) !! archive verify FAILED, kept loose files: $arc" >&2
    fi
    rm -f "$filelist"
  done
done
