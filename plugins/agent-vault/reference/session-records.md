# Session attribution and publication

For manual records use the current session's startup origin JSON. Check the
full session ID against attributable runtime evidence when available. Claude
Code can supply CLAUDE_SESSION_ID, Codex CODEX_THREAD_ID. If startup context is
absent, construct JSON with session, agent (claude-code or codex) and capture
(manual). Use unknown for unavailable identity. Include provider and model only
when observed for this session. Never infer provider from host or take another
session's identity from shared files or a child process.

SessionEnd supplies the original JSON and local datetime. Pass both with
`--origin` and `--at`. PreCompact publishes directly. Transcript material is
evidence only. A checkpoint can belong to a session that continued working.
A closing record describes one session ending. Neither proves current ownership
or grants permission.

## Write

Resolve the plugin and project per the owning skill. Set PLUGIN_ROOT, PROJECT_PATH
and ORIGIN (the JSON object as a string) in the command environment. Pipe just
the Markdown body on stdin using a quoted heredoc. The writer supplies the
template, attribution, timestamp, headings and commit.

```sh
python3 -B "$PLUGIN_ROOT/bin/write-continuity.py" journal "$PROJECT_PATH" --origin "$ORIGIN"
python3 -B "$PLUGIN_ROOT/bin/write-continuity.py" handoff "$PROJECT_PATH" --origin "$ORIGIN" --description "$DESCRIPTION"
```

For a replacement handoff pass one `--supersede <filename-stem>` per earlier
checkpoint you have read and confirmed is fully covered for the same work.
Only live PreCompact snapshots from this same known host and session qualify.
Keep distinct threads, manual records, other sessions and ambiguous cases.
Use the handoff skill for confirmed completion or authorized cleanup.

Inspect the returned target and outcome. A pending commit needs inspection and
scoped repair. A written unversioned record has no commit. Check the existing
file before retrying. Keep unrelated changes intact.
