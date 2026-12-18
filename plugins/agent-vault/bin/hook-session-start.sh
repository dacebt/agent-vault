#!/usr/bin/env bash
# hook-session-start.sh — SessionStart hook.
#
# Silently injects a vault orientation preamble when the current working directory
# resolves to a project tracked by Agent Vault. Otherwise exits 0 with no
# output — sessions outside the vault must never see plugin behavior.

set -euo pipefail

PLUGIN_ROOT="${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}}"

hook_input="$(cat)"

vault="$("$PLUGIN_ROOT/bin/find-vault.sh" 2>/dev/null)" || exit 0
project_path="$("$PLUGIN_ROOT/bin/resolve-project.sh" "$vault" 2>/dev/null)" || exit 0

# Project hasn't been bootstrapped in the vault — silent skip. The agent can run
# agent-vault:bootstrap when it actually wants to start tracking this project.
[[ -d "$project_path" ]] || exit 0

context="$("$PLUGIN_ROOT/bin/vault-index.sh" "$project_path" --preamble 2>/dev/null)" || exit 0
[[ -n "$context" ]] || exit 0

if origin="$(python3 "$PLUGIN_ROOT/bin/continuity.py" origin "${1:-unknown}" manual <<<"$hook_input" 2>/dev/null)"; then
  context+=$'\n'"Current session for manual records: $origin"
fi

# Emit additionalContext via JSON so Claude Code injects it as context, not a transcript message.
if command -v jq >/dev/null 2>&1; then
  jq -n --arg ctx "$context" '{
    hookSpecificOutput: {
      hookEventName: "SessionStart",
      additionalContext: $ctx
    }
  }'
else
  # Fallback: plain stdout still surfaces in transcript mode, just less elegantly.
  printf '%s\n' "$context"
fi
