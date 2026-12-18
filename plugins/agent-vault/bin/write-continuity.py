"""Publish one attributed entry or snapshot under a project directory lock."""
from __future__ import annotations

import argparse
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from continuity import entries, origin, split_record

BIN = Path(__file__).resolve().parent


def publish(path: Path, text: str, *, replace: bool = False) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(text.encode())
            stream.flush()
            os.fsync(stream.fileno())
            if replace:
                temp.chmod(path.stat().st_mode)
                temp.replace(path)
            else:
                os.link(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def check_clean(path: Path) -> None:
    result = subprocess.run(["git", "-C", path.parent, "status", "--porcelain", "--", path.name],
                            capture_output=True)
    if result.stdout:
        raise RuntimeError(f"pending edits in {path}, inspect before publishing")
    if result.returncode and b"not a git repository" not in result.stderr:
        raise RuntimeError(result.stderr.decode(errors="replace"))


def append(path: Path, info: dict, when: datetime, body: str) -> list[Path]:
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    existing = path.exists()
    if existing:
        check_clean(path)
        text = path.read_bytes().decode()
        if text.startswith("---\n"):
            header, end, rest = text.partition("\n---\n")
            if not end:
                raise ValueError("incomplete journal frontmatter")
            header = re.sub(r'(?m)(^generated:\n(?:  .*\n)*?  at: ).*$',
                            rf'\g<1>"{stamp}"', header, count=1)
            text = header + end + rest
        for _, previous, content in entries(text):
            if (info["session"] != "unknown" and previous.get("session") == info["session"]
                    and previous.get("agent") == info["agent"] and content == body):
                return []
    else:
        template = (BIN.parent / "templates/journal-entry.md").read_text()
        text = template.replace("{{DATE}}", path.stem).replace("{{TIMESTAMP}}", stamp)
    heading = f'## {when:%H:%M} — session {info["session"][:8]}'
    metadata = json.dumps(info, ensure_ascii=True).replace("--", r"\u002d\u002d")
    entry = f"{heading}\n<!-- {metadata} -->\n\n{body}\n"
    separator = "\n" * max(0, 2 - (len(text) - len(text.rstrip("\n"))))
    publish(path, text + separator + entry, replace=existing)
    return [path]


def snapshot(directory: Path, info: dict, when: datetime, body: str,
             description: str, supersede: list[str]) -> list[Path]:
    if not description.strip() or len(description) > 100 or description.splitlines() != [description]:
        raise ValueError("expected one description line of 1–100 characters")
    base = when.strftime("%Y-%m-%d-%H%M")
    metadata = "".join(f"{key}: {json.dumps(value)}\n" for key, value in info.items())
    text = (BIN.parent / "templates/handoff.md").read_text()
    text = text.replace("{{TIMESTAMP}}", when.isoformat(timespec="seconds"))
    text = text.replace("{{DATETIME}}", when.strftime("%Y-%m-%d %H:%M"))
    text = text.replace('session: "{{SESSION_ID}}"\n', metadata)
    text = text.replace("  {{DESCRIPTION}}", "  " + description.strip())
    for sequence in range(10000):
        stem = base if sequence == 0 else f"{base}-{sequence:04}"
        path = directory / f"{stem}.md"
        try:
            publish(path, text.rstrip() + "\n\n" + body + "\n")
            break
        except FileExistsError:
            continue
    else:
        raise FileExistsError("handoff filenames exhausted")
    changed = [path]
    for prior in supersede:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}-\d{4}(?:-\d{4})?", prior) or prior >= stem:
            continue
        old = directory / f"{prior}.md"
        if old.is_symlink() or not old.is_file():
            continue
        fields, _ = split_record(old.read_text())
        if (fields.get("handoff_status") != "live" or info["session"] == "unknown"
                or info["agent"] == "unknown" or fields.get("session") != info["session"]
                or fields.get("agent") != info["agent"] or fields.get("capture") != "precompact"):
            continue
        check_clean(old)
        subprocess.run([BIN / "mark-handoff-spent.sh", directory.parent, prior], check=True)
        changed.append(old)
    return changed


def commit(project: Path, paths: list[Path]) -> None:
    git = ["git", "-C", str(project)]
    repo = subprocess.run(git + ["rev-parse", "--show-toplevel"], capture_output=True)
    if repo.returncode:
        if b"not a git repository" not in repo.stderr:
            raise RuntimeError(repo.stderr.decode(errors="replace"))
        print("result=written-unversioned")
        return
    subprocess.run([BIN / "vault-commit.sh", f"docs(vault): {paths[0].stem}", *paths], check=True)
    for path in paths:
        relative = path.relative_to(project).as_posix()
        blob = subprocess.run(git + ["show", f"HEAD:./{relative}"], capture_output=True)
        if blob.returncode or blob.stdout != path.read_bytes():
            raise RuntimeError(f"commit-pending: {path}")
    print("result=written")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["journal", "handoff"])
    parser.add_argument("project", type=Path)
    parser.add_argument("--origin", type=json.loads, required=True)
    parser.add_argument("--at", type=datetime.fromisoformat)
    parser.add_argument("--description", default="")
    parser.add_argument("--supersede", action="append", default=[])
    args = parser.parse_args()
    info = origin(args.origin, args.origin["agent"], args.origin["capture"])
    when = (args.at or datetime.now()).astimezone()
    body = sys.stdin.read().strip()
    if not body:
        parser.error("empty record")
    project = args.project.resolve(strict=True)
    directory = project / ("journal" if args.kind == "journal" else "handoffs")
    if directory.is_symlink():
        parser.error("record directory is a symlink")
    fd = os.open(project, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        directory.mkdir(exist_ok=True)
        if args.kind == "journal":
            path = directory / f"{when:%Y-%m-%d}.md"
            if path.is_symlink():
                parser.error("journal is a symlink")
            paths = append(path, info, when, body)
            if not paths:
                print("result=already-present")
                paths = [path]
        else:
            paths = snapshot(directory, info, when, body, args.description, args.supersede)
        print(f"target={paths[0]}", flush=True)
        commit(project, paths)
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
