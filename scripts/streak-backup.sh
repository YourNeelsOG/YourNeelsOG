#!/bin/sh
# Backup for the daily profile PR: starts the workflow by hand when GitHub's own
# schedule has not merged today's PR yet. Manual runs start at once, scheduled ones
# can be hours late. Safe to run any number of times: the workflow skips itself
# once config/last-refresh.txt holds today's UTC date.
set -eu
repo=YourNeelsOG/YourNeelsOG
today=$(date -u +%F)
stamp=$(gh api "repos/$repo/contents/config/last-refresh.txt" -H "Accept: application/vnd.github.raw" 2>/dev/null || true)
if [ "$stamp" = "$today" ]; then
  echo "today's profile PR is already merged ($today)"
  exit 0
fi
gh workflow run update-terminal.yml -R "$repo"
echo "started the profile workflow for $today"
