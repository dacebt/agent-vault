#!/usr/bin/env bash
# vault-index.sh — produce a structured listing of a project's vault state.
#
# Usage: vault-index.sh <project-path> [--preamble|--full|--live]
#
# Modes:
#   --preamble  Read-only resource map with a journal excerpt and recent handoff
#               references for SessionStart; does not query tasks or audit the graph.
#   --full      Verbose listing for the agent-vault:orient skill. All statuses listed,
#               with mtime per task, plus recent journal entries and recent decisions.

set -euo pipefail

project_path="${1:?usage: vault-index.sh <project-path> [--preamble|--full|--live]}"
mode="${2:---preamble}"

task_db="$(dirname "$0")/task-db.py"
docs_dir="$project_path/docs"
decisions_dir="$docs_dir/decisions"
knowledge_dir="$project_path/knowledge"

project_name="$(basename "$project_path")"

# Portable mtime in YYYY-MM-DD (BSD stat on mac, GNU stat on linux).
mtime() {
  stat -f '%Sm' -t '%Y-%m-%d' "$1" 2>/dev/null || stat -c '%y' "$1" 2>/dev/null | cut -d' ' -f1
}

# SQLite-backed tasks as JSON. A missing or invalid database is a broken project
# contract, so orientation fails closed instead of reporting an empty board.
task_json() {
  local status="$1"
  if [[ "$status" == "in-progress" ]]; then
    python3 "$task_db" list "$project_path" --status in-progress --status blocked
  else
    python3 "$task_db" list "$project_path" --status "$status"
  fi
}

task_count() {
  task_json "$1" | jq 'length'
}

task_lines() {
  task_json "$1" | jq -r '.[] | [.generated_at[0:10], .task_key, .title, .task_status] | @tsv'
}

portable_days_ago() {
  local days="$1"
  date -v-"${days}"d +%Y-%m-%d 2>/dev/null || date -d "$days days ago" +%Y-%m-%d
}

recent_done_count() {
  local days="$1" since
  since="$(portable_days_ago "$days")"
  task_json "done" | jq --arg since "$since" '[.[] | select(.completed_at[0:10] >= $since)] | length'
}

recent_done_lines() {
  local days="$1" since
  since="$(portable_days_ago "$days")"
  task_json "done" | jq -r --arg since "$since" \
    '.[] | select(.completed_at[0:10] >= $since) | [.completed_at[0:10], .task_key, .title, .task_status] | @tsv'
}

task_title() {
  local f="$1"
  awk '/^# / { sub(/^# /, ""); print; exit }' "$f" 2>/dev/null || true
}

continuity="$(dirname "$0")/continuity.py"

emit_preamble() {
  local plugin_root route purpose
  plugin_root="$(cd "$(dirname "$0")/.." && pwd)"
  echo "Project vault: $project_name"
  echo "Root: $project_path"
  echo
  echo "Where to find information — paths relative to the vault root:"
  if [[ -f "$knowledge_dir/index.md" ]]; then
    echo "- knowledge/index.md — project knowledge and topic navigation"
  elif [[ -d "$knowledge_dir" ]]; then
    echo "- knowledge/ — project knowledge and topic notes"
  fi
  for route in docs/decisions journal handoffs; do
    [[ -d "$project_path/$route" ]] || continue
    case "$route" in
      docs/decisions) purpose="recorded choices and their rationale" ;;
      journal) purpose="dated history of work, findings, and outcomes" ;;
      handoffs) purpose="context for fresh sessions" ;;
    esac
    echo "- $route/ — $purpose"
  done
  echo "- $plugin_root/reference/task-commands.md — finding, creating, editing, and moving tasks"

  python3 "$continuity" --preamble "$project_path"
  echo
  echo "Use these references when relevant to the current request. Recent records provide continuity; verify their current relevance before treating them as work to resume."
}

emit_full() {
  echo "# $project_name"
  echo
  echo "Path: \`$project_path\`"
  echo

  for status in in-progress todo backlog; do
    local count
    count="$(task_count "$status")"
    echo "## tasks/$status ($count)"
    if [[ "$count" != "0" ]]; then
      task_lines "$status" | while IFS=$'\t' read -r touched id title task_status; do
        label=""; [[ "$task_status" == "blocked" ]] && label=" [blocked]"
        echo "- [$touched] \`$id\`${label} — ${title:-(no title)}"
      done
    fi
    echo
  done

  local done_count
  done_count="$(recent_done_count 14)"
  echo "## done tasks — last 14 days ($done_count)"
  if [[ "$done_count" != "0" ]]; then
    recent_done_lines 14 | while IFS=$'\t' read -r completed id title _status; do
      echo "- [$completed] \`$id\` — ${title:-(no title)}"
    done
  fi
  echo

  echo "## Recent journal entries and live handoffs"
  python3 "$continuity" --full "$project_path"
  echo

  echo "## decisions — last 5"
  if [[ -d "$decisions_dir" ]]; then
    find "$decisions_dir" -maxdepth 1 -name '*.md' -type f ! -name 'index.md' ! -name 'log.md' 2>/dev/null | sort -r | head -5 | while read -r f; do
      dname="$(basename "$f" .md)"
      dtitle="$(task_title "$f")"
      echo "- \`$dname\` — ${dtitle:-(untitled)}"
    done
  fi
  echo

  echo "## knowledge — most-recently-edited 8 (the second brain)"
  if [[ -d "$knowledge_dir" ]]; then
    "$(dirname "$0")/list-newest.sh" "$knowledge_dir" | head -8 | while read -r f; do
      kname="$(basename "$f" .md)"
      ktitle="$(task_title "$f")"
      echo "- [$(mtime "$f")] \`$kname\` — ${ktitle:-(untitled)}"
    done
  fi
}

case "$mode" in
  --preamble) emit_preamble ;;
  --live)     python3 "$continuity" --live "$project_path" ;;
  --full)     emit_full ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac
