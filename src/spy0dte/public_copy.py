"""The public copy: this project on GitHub for anyone to read, cleaned of what's private.

Two repositories: this one (private) and `REPO` (public, a portfolio piece: the owner's choice
of 2026-11-23). After every push here, `uv run spy0dte-public` brings the public one up to
date: for each commit pushed here since the last one it carried over, it takes the files git
keeps at that commit (only what's committed: never `data/`, `.env` or anything git ignores),
cleans them (`clean`), checks the result for anything private (`leaks`), and commits it there
with the same message and date, by GitHub's private address. Nothing is pushed unless every
commit passes; one that doesn't stops the run with the reason and leaves the public copy as
it was.

Cleaning:
- `LEFT_OUT`: folders that stay here (the editor's settings; `public/` is placed instead).
- `public/`: the public copy's own files, at the same place there (its README, the case study;
  the screenshots), so `public/README.md` is the public README and this README becomes
  `docs/OPERATING.md` there (`MOVED`).
- Text between `<!-- private -->` and `<!-- /private -->` lines is taken out.
- This Mac's home folder becomes `/Users/you`, and the email in pyproject.toml GitHub's
  private address.

Checking (`leaks`): no value from `.env` anywhere in the files or the messages (read by this
program only: they're never printed, only the name of the one found), no key or token of a
known shape, no email address but the allowed kinds, no home folder but the placeholders.
None of the private values is written in this file: it's public too.

    uv run spy0dte-public             # carry the pushed commits over and push them
    uv run spy0dte-public --dry-run   # build and check them; commit and push nothing
"""

from __future__ import annotations

import argparse
import io
import os
import re
import shutil
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
REPO = "DeanTerrizzi/spy-options-research-platform"
CLONE = Path.home() / "Projects" / "spy-options-research-platform"  # the public copy's folder
AUTHOR = ("Dean Terrizzi", "11674389+DeanTerrizzi@users.noreply.github.com")
LEFT_OUT = (".vscode/", "public/")
PUBLIC_DIR = "public/"
MOVED = {"README.md": "docs/OPERATING.md"}
HOME_PLACEHOLDER = "/Users/you"
TRAILER = "Private-Commit:"  # each public commit names the private one it carries

# (markers on lines of their own, so a mention of them in a sentence stays)
PRIVATE_BLOCK = re.compile(
    r"^[ \t]*<!-- private -->[ \t]*\n.*?^[ \t]*<!-- /private -->[ \t]*(\n|\Z)", re.S | re.M
)
PYPROJECT_EMAIL = re.compile(r'(authors\s*=\s*\[[^\]]*?email\s*=\s*")[^"]*(")', re.S)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
# Addresses that may appear: GitHub's private ones, Claude's co-author line, examples and
# tests' made-up ones, and the user@host of a machine on the home network (ssh).
ALLOWED_EMAIL = re.compile(
    r"(@users\.noreply\.github\.com|^noreply@anthropic\.com|@example\.(com|org|net)|@b\.com"
    r"|@[\w-]+\.local)$"
)
HOME = re.compile(r"/Users/([A-Za-z0-9._-]+)")
ALLOWED_HOMES = {"you", "x", "Shared", "YOUR-NAME"}
# Keys and tokens by their published shapes.
SHAPES = {
    "a private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "an AWS key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "an Anthropic key": re.compile(r"\bsk-ant-[\w-]{20,}"),
    "an OpenAI-style key": re.compile(r"\bsk-[A-Za-z0-9]{32,}"),
    "a GitHub token": re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|github_pat_\w{20,}"),
    "a Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "a Google client secret": re.compile(r"\bGOCSPX-[\w-]{20,}"),
    "a Google token": re.compile(r"\bya29\.[\w-]{20,}|\b1//0[\w-]{30,}"),
    "a Slack token": re.compile(r"\bxox[abprs]-[\w-]{10,}"),
    "an Alpaca key": re.compile(r"\b[PA]K[A-Z0-9]{18}\b"),
}
NEVER = re.compile(r"(^|/)(\.env|rclone\.conf|creds\.txt|[^/]*\.pem)$|^data/")
MIN_SECRET = 6  # shorter .env values (a "true", a port) would match everywhere


class Refused(Exception):
    """The public copy can't take this commit: the reasons, one a line."""


# --- cleaning and checking: pure, on {path: bytes} ---


def _text(content: bytes) -> str | None:
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return None


def clean(files: dict[str, bytes], home: str) -> dict[str, bytes]:
    """The private repository's files as the public copy has them."""
    out: dict[str, bytes] = {}
    for path, content in files.items():
        if path.startswith(LEFT_OUT):
            continue
        out[MOVED.get(path, path)] = content
    for path, content in files.items():  # the public copy's own files, in their places
        if path.startswith(PUBLIC_DIR) and len(path) > len(PUBLIC_DIR):
            out[path[len(PUBLIC_DIR) :]] = content
    for path, content in list(out.items()):
        text = _text(content)
        if text is None:
            continue
        changed = PRIVATE_BLOCK.sub("", text)
        if home and home != "/":
            changed = changed.replace(home.rstrip("/"), HOME_PLACEHOLDER)
        if path == "pyproject.toml":
            changed = PYPROJECT_EMAIL.sub(rf"\g<1>{AUTHOR[1]}\g<2>", changed)
        if changed != text:
            out[path] = changed.encode("utf-8")
    return out


def _found_in(where: str, text: str, secrets: dict[str, str]) -> list[str]:
    found = []
    for name, value in secrets.items():
        if len(value) >= MIN_SECRET and value in text:
            found.append(f"{where}: the value of {name} from .env")
    for kind, shape in SHAPES.items():
        if shape.search(text):
            found.append(f"{where}: what looks like {kind}")
    for address in sorted(set(EMAIL.findall(text))):
        if not ALLOWED_EMAIL.search(address):
            found.append(f"{where}: an email address ({address.split('@')[0][:2]}…)")
    for name in sorted(set(HOME.findall(text))):
        if name not in ALLOWED_HOMES:
            found.append(f"{where}: a home folder (/Users/{name[:2]}…)")
    return found


def leaks(files: dict[str, bytes], message: str, secrets: dict[str, str]) -> list[str]:
    """Everything private in the files or the commit message (empty: it can go public)."""
    found = []
    for path in sorted(files):
        if NEVER.search(path):
            found.append(f"{path}: a file that never goes public")
            continue
        text = _text(files[path])
        found += _found_in(path, text if text is not None else "", secrets)
        if text is None:  # a picture or the like: only the secrets themselves
            for name, value in secrets.items():
                if len(value) >= MIN_SECRET and value.encode() in files[path]:
                    found.append(f"{path}: the value of {name} from .env")
    return found + _found_in("the commit message", message, secrets)


def env_values(project: Path) -> dict[str, str]:
    """The values in `.env`, by name, to look for (never to show)."""
    path = project / ".env"
    if not path.exists():
        return {}
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip().removeprefix("export ").strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    return values


# --- git ---


def _git(where: Path, *args: str, env: dict | None = None, data: bytes | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(where), *args], capture_output=True, input=data, env=env, check=False
    )
    if result.returncode != 0:
        raise Refused(f"git {args[0]} failed: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout.decode()


def files_at(project: Path, commit: str) -> dict[str, bytes]:
    """The files git keeps at a commit, by path."""
    archive = subprocess.run(
        ["git", "-C", str(project), "archive", "--format=tar", commit],
        capture_output=True, check=True,
    )  # fmt: skip
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
        for member in tar.getmembers():
            if member.isfile():
                files[member.name] = tar.extractfile(member).read()
    return files


@dataclass(frozen=True)
class Commit:
    sha: str
    when: str  # the author's date, as git prints it (ISO 8601)
    message: str


def commits_after(project: Path, since: str | None, upto: str) -> list[Commit]:
    """The private commits after `since` up to `upto`, oldest first (only `upto`, if none)."""
    span = f"{since}..{upto}" if since else f"-1 {upto}"
    out = _git(project, "log", "--reverse", "--format=%H%x00%aI%x00%B%x01", *span.split())
    found = []
    for record in out.split("\x01"):
        if record.strip():
            sha, when, message = record.strip("\n").split("\x00", 2)
            found.append(Commit(sha, when, message.strip()))
    return found


def carried_through(clone: Path) -> str | None:
    """The private commit the public copy's latest commit carries, if it has one."""
    try:
        message = _git(clone, "log", "-1", "--format=%B")
    except Refused:  # no commits yet
        return None
    for line in reversed(message.splitlines()):
        if line.startswith(TRAILER):
            return line.removeprefix(TRAILER).strip()
    return None


def public_message(commit: Commit, first: bool) -> str:
    """The public commit's message: the private one's (the first, a snapshot's), and where
    it came from."""
    if first:
        body = (
            f"The project as of {commit.when[:10]}\n\n"
            "A public copy of a private repository, cleaned of credentials and personal\n"
            "settings. From here on each commit there is carried over as it's made."
        )
        ends = [ln for ln in commit.message.splitlines() if ln.startswith("Co-Authored-By:")]
        if ends:
            body += "\n\n" + "\n".join(ends)
    else:
        body = commit.message
    return f"{body}\n\n{TRAILER} {commit.sha[:12]}"


def _mirror(files: dict[str, bytes], clone: Path) -> None:
    """Make the files git keeps in the clone exactly these. What git ignores there (a .venv
    for running the tests in it, caches) stays."""
    for rel in _git(clone, "ls-files", "-z").split("\0"):
        if not rel or rel in files:
            continue
        path = clone / rel
        path.unlink(missing_ok=True)
        for folder in path.parents:  # and the folders that leaves empty
            if folder == clone or not folder.is_dir() or any(folder.iterdir()):
                break
            folder.rmdir()
    for rel, content in files.items():
        target = clone / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or target.read_bytes() != content:
            target.write_bytes(content)


@dataclass
class Result:
    carried: list[str]  # the public commits made, by first line
    skipped: int  # private commits that changed nothing public
    pushed: bool


def _exists(clone: Path, ref: str) -> bool:
    found = subprocess.run(
        ["git", "-C", str(clone), "rev-parse", "--verify", "-q", ref], capture_output=True,
        check=False,
    )  # fmt: skip
    return found.returncode == 0


def _start_from_public(clone: Path, branch: str) -> None:
    """Put the clone back to what the public copy has (nothing, before its first commit), so
    a commit made here and never pushed can't count as carried over."""
    if _exists(clone, f"origin/{branch}"):
        _git(clone, "checkout", "-q", "-f", "-B", branch, f"origin/{branch}")
        _git(clone, "reset", "-q", "--hard", f"origin/{branch}")
    else:  # an empty public repository: the branch starts again from nothing
        _git(clone, "symbolic-ref", "HEAD", f"refs/heads/{branch}")
        if _exists(clone, f"refs/heads/{branch}"):
            _git(clone, "update-ref", "-d", f"refs/heads/{branch}")


def sync(
    project: Path = PROJECT,
    clone: Path = CLONE,
    remote: str = f"https://github.com/{REPO}.git",
    *,
    home: str | None = None,
    secrets: dict[str, str] | None = None,
    dry_run: bool = False,
    branch: str = "main",
) -> Result:
    """Carry every pushed private commit the public copy hasn't got over to it, and push."""
    home = str(Path.home()) if home is None else home
    secrets = env_values(project) if secrets is None else secrets
    upto = _git(project, "rev-parse", "HEAD").strip()
    if not dry_run and not _exists(project, f"origin/{branch}"):
        raise Refused(f"this repository has no origin/{branch} to follow")
    if not dry_run:
        pushed_here = subprocess.run(
            ["git", "-C", str(project), "merge-base", "--is-ancestor", upto, f"origin/{branch}"],
            capture_output=True, check=False,
        ).returncode == 0  # fmt: skip
        if not pushed_here:
            raise Refused("push this repository first: the public copy follows what's pushed")
    if not (clone / ".git").exists():
        clone.parent.mkdir(parents=True, exist_ok=True)
        got = subprocess.run(
            ["git", "clone", "-q", remote, str(clone)], capture_output=True, check=False
        )
        if got.returncode != 0:
            raise Refused(f"couldn't fetch the public copy: {got.stderr.decode().strip()}")
    else:
        _git(clone, "fetch", "-q", "origin")
    _git(clone, "config", "user.name", AUTHOR[0])
    _git(clone, "config", "user.email", AUTHOR[1])
    _start_from_public(clone, branch)
    since = carried_through(clone)
    first = since is None
    carried, skipped, pushed = [], 0, False
    try:
        for commit in commits_after(project, since, upto):
            files = clean(files_at(project, commit.sha), home)
            message = public_message(commit, first)
            if found := leaks(files, message, secrets):
                raise Refused(f"commit {commit.sha[:12]} can't go public:\n  " + "\n  ".join(found))
            _mirror(files, clone)
            _git(clone, "add", "-A")
            if not first and not _git(clone, "status", "--porcelain").strip():
                skipped += 1
                continue
            env = {**os.environ, "GIT_AUTHOR_DATE": commit.when}
            _git(clone, "commit", "-q", "-F", "-", env=env, data=message.encode())
            carried.append(message.splitlines()[0])
            first = False
        if carried and not dry_run:
            _git(clone, "push", "-q", "origin", f"HEAD:{branch}")
            _git(clone, "fetch", "-q", "origin")
            pushed = True
        return Result(carried, skipped, pushed)
    finally:
        if not pushed:  # leave the clone as the public copy has it
            _start_from_public(clone, branch)


def main() -> None:
    parser = argparse.ArgumentParser(description="Bring the public copy on GitHub up to date.")
    parser.add_argument("--dry-run", action="store_true", help="build and check; push nothing")
    parser.add_argument("--clone", type=Path, default=CLONE, help="the public copy's folder")
    args = parser.parse_args()
    if shutil.which("git") is None:
        raise SystemExit("git isn't installed.")
    try:
        result = sync(clone=args.clone, dry_run=args.dry_run)
    except Refused as e:
        raise SystemExit(f"Nothing went public: {e}") from None
    if not result.carried:
        print("The public copy is up to date.")
        return
    word = "Checked" if args.dry_run else "Carried over"
    print(f"{word} {len(result.carried)} commit{'s' * (len(result.carried) != 1)}:")
    for line in result.carried:
        print(f"  - {line}")
    if result.skipped:
        print(f"({result.skipped} changed nothing the public copy has.)")
    print(f"Pushed to https://github.com/{REPO}" if result.pushed else "Nothing was pushed.")


if __name__ == "__main__":
    main()
