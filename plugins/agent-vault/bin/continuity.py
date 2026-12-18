"""Read journal entries and live handoffs, preserving their originating session."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from typing import Iterator


def origin(event: dict, agent: str, capture: str) -> dict[str, str]:
    def value(*keys: str) -> str:
        for key in keys:
            item = event.get(key)
            if isinstance(item, str) and re.fullmatch(r"[\w./:@+ -]{1,200}", item.strip()):
                return item.strip()
        return "unknown"

    if agent not in {"claude-code", "codex", "unknown"}:
        raise ValueError("invalid originating agent")
    if capture not in {"manual", "precompact", "session_end"}:
        raise ValueError("invalid capture")
    info = dict(session=value("session_id", "session"), agent=agent, capture=capture,
                provider=value("model_provider", "provider"), model=value("model"))
    if capture == "precompact":
        info["trigger"] = value("trigger", "compaction_trigger")
    if capture == "session_end":
        info["reason"] = value("reason")
    return info


def split_record(text: str) -> tuple[dict[str, str], str]:
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text
    header, end, body = (text[4:] + "\n").partition("\n---\n")
    if not end:
        return {}, text
    fields = {}
    lines = iter(header.splitlines())
    block = ""
    for line in lines:
        if block and line.startswith((" ", "\t")):
            fields[block] = (fields[block] + " " + line.strip()).strip()
            continue
        block = ""
        key, sep, raw = line.partition(":")
        if not sep or not key.isidentifier():
            continue
        raw = raw.strip()
        if raw in {"|", "|-", "|+", ">", ">-", ">+"}:
            block = key
            raw = ""
        elif raw.startswith('"'):
            try:
                raw = json.loads(raw)
            except ValueError:
                pass
        fields[key] = raw.strip("'")
    return fields, body


HEADING = re.compile(r"^## (\d\d:\d\d) — session (\S+).*?$", re.M)
MARKER = re.compile(r"^<!-- (\{.*\}) -->[ \t]*$", re.M)


def entries(body: str) -> Iterator[tuple[str, dict, str]]:
    headings = list(HEADING.finditer(body))
    for i, heading in enumerate(headings):
        end = headings[i+1].start() if i+1 < len(headings) else len(body)
        content = body[heading.end():end].strip()
        info = {"session": heading[2]}
        marker = MARKER.match(content)
        if marker:
            try:
                data = json.loads(marker[1])
                if isinstance(data, dict):
                    info.update({k: v for k, v in data.items() if isinstance(v, str)})
            except ValueError:
                pass
            content = content[marker.end():].strip()
        legacy = re.match(r"^session: (\S+)\s*", content)
        if legacy:
            info["session"] = legacy[1]
            content = content[legacy.end():]
        yield heading[1], info, content


def paragraph(body: str) -> str:
    lines = []
    for line in body.splitlines():
        if not line.strip() or line.startswith(("#", "---", "<!--")):
            if lines:
                break
        else:
            lines.append(line.strip())
    return " ".join(lines)


def label(info: dict, full: bool) -> str:
    session = info.get("session", "")
    values = [info.get("agent"), session if full else session[:8], info.get("capture")]
    return " · ".join(clipped(value, 200 if full else 16) for value in values if value)


def records(directory: Path) -> Iterator[Path]:
    for path in sorted(directory.glob("*.md"), key=lambda file: file.stem, reverse=True):
        if path.name not in {"index.md", "log.md"} and path.is_file() and not path.is_symlink():
            yield path


def clipped(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text[:limit] + ("…" if len(text) > limit else "")


def journal(project: Path, full: bool) -> None:
    remaining = 5 if full else 1
    for path in records(project / "journal"):
        fields, body = split_record(path.read_text())
        sections = list(entries(body))
        if not sections:
            sections = [("", {}, fields.get("description") or body)]
        for time, info, content in sorted(reversed(sections), key=lambda item: item[0], reverse=True):
            excerpt = paragraph(content)
            if not excerpt:
                continue
            prefix = "-" if full else "\nLatest journal:"
            print(f"{prefix} journal/{path.name} {time} {label(info, full)}".rstrip())
            print(clipped(excerpt, 120 if full else 400))
            remaining -= 1
            if not remaining:
                return


def handoffs(project: Path, full: bool) -> None:
    index = project / "index.md"
    version = split_record(index.read_text())[0].get("okf_version") if index.is_file() else None
    count = 0
    for path in records(project / "handoffs"):
        fields, body = split_record(path.read_text())
        state = fields.get("handoff_status")
        if not state and version in (None, "0.1"):
            state = fields.get("status")
        if state == "spent":
            continue
        count += 1
        if not full and count > 3:
            continue
        if count == 1:
            print("\nLive handoffs:")
        summary = fields.get("description") or paragraph(body)
        print(f"- handoffs/{path.name}", label(fields, full), clipped(summary, 200))
    if not full and count > 3:
        print(f"{count - 3} more live handoffs (vault-index.sh --live)")


if __name__ == "__main__":
    mode, *args = sys.argv[1:]
    if mode == "origin":
        print(json.dumps(origin(json.load(sys.stdin), *args)))
    else:
        project = Path(args[0])
        if mode != "--live":
            journal(project, mode == "--full")
        handoffs(project, mode != "--preamble")
