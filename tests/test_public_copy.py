import shutil
import subprocess

import pytest

from spy0dte import public_copy as pc

# Built from pieces, so this file, which goes public too, holds none of them whole.
HOME = "/Users/" + "alex"
SECRET = "s3cr3t" + "-value-42"
TOKEN = "sk-" + "ant-" + "x" * 30
EMAIL = "alex.real" + "@" + "mail.com"


def test_the_public_copy_is_cleaned():
    files = {
        ".vscode/settings.json": b"{}",
        "README.md": b"# The bot's own manual\n",
        "public/README.md": b"# The case study\n",
        "public/docs/screenshots/today.png": b"\x89PNG\x00\xff",
        "CLAUDE.md": (
            b"# Notes\n- shared\n<!-- private -->\n- personal\n- more\n<!-- /private -->\n"
            b"- kept: wrap it in `<!-- private -->` and `<!-- /private -->` lines\n"
        ),
        "pyproject.toml": b'[project]\nauthors = [\n    { name = "A", email = "'
        + EMAIL.encode()
        + b'" },\n]\n',
        "docs/setup.md": f"Folder: {HOME}/Projects/bot/data\n".encode(),
        "src/x.py": b"print(1)\n",
    }
    out = pc.clean(files, HOME)
    assert ".vscode/settings.json" not in out
    assert not any(path.startswith("public/") for path in out)
    assert out["README.md"] == b"# The case study\n"
    assert out["docs/OPERATING.md"] == b"# The bot's own manual\n"
    assert out["docs/screenshots/today.png"] == b"\x89PNG\x00\xff"
    claude = out["CLAUDE.md"].decode()
    assert "personal" not in claude and "- shared\n- kept" in claude
    assert "`<!-- private -->` and `<!-- /private -->`" in claude  # a mention stays
    assert EMAIL not in out["pyproject.toml"].decode()
    assert pc.AUTHOR[1] in out["pyproject.toml"].decode()
    assert out["docs/setup.md"].decode() == "Folder: /Users/you/Projects/bot/data\n"
    assert out["src/x.py"] == b"print(1)\n"


def test_anything_private_is_found_and_named_never_shown():
    files = {
        "docs/a.md": f"topic: {SECRET}\n".encode(),
        "src/b.py": f"KEY = '{TOKEN}'\n".encode(),
        "docs/c.md": f"write to {EMAIL} or {HOME}/x\n".encode(),
        ".env": b"X=1\n",
        "data/quotes/2026-11-20.csv": b"t,bid,ask\n",
        "docs/d.png": b"\x89PNG\xff" + SECRET.encode(),
    }
    found = pc.leaks(files, f"a message with {SECRET}", {"NTFY_TOPIC": SECRET, "PORT": "80"})
    text = "\n".join(found)
    assert SECRET not in text and TOKEN not in text and EMAIL not in text  # named, not shown
    assert "docs/a.md: the value of NTFY_TOPIC from .env" in found
    assert "the commit message: the value of NTFY_TOPIC from .env" in found
    assert "docs/d.png: the value of NTFY_TOPIC from .env" in found
    assert "src/b.py: what looks like an Anthropic key" in found
    assert any(line.startswith("docs/c.md: an email address") for line in found)
    assert any(line.startswith("docs/c.md: a home folder") for line in found)
    assert ".env: a file that never goes public" in found
    assert "data/quotes/2026-11-20.csv: a file that never goes public" in found
    assert not any("PORT" in line for line in found)  # too short to look for


def test_what_may_appear_passes():
    text = (
        "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n"
        f"by {pc.AUTHOR[1]}; ssh pi@spybot-pi.local; /Users/you/Projects; /Users/x/Drive\n"
        "a@b.com, someone@example.com, GoogleDrive-a@b.com\n"
    )
    assert pc.leaks({"docs/ok.md": text.encode()}, text, {"TT_SECRET": "elsewhere-only"}) == []


def test_env_values_are_read_by_name(tmp_path):
    (tmp_path / ".env").write_text("# a comment\nTT_SECRET='abc def'\nexport NTFY_TOPIC=t-1\n\n")
    assert pc.env_values(tmp_path) == {"TT_SECRET": "abc def", "NTFY_TOPIC": "t-1"}
    assert pc.env_values(tmp_path / "nowhere") == {}


def _run(where, *args):
    return subprocess.run(
        ["git", "-C", str(where), "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip


def _commit(repo, files, message):
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    _run(repo, "add", "-A")
    _run(repo, "commit", "-q", "-m", message)
    _run(repo, "push", "-q", "origin", "main")


def _public_log(remote):
    return _run(remote, "log", "--format=%an <%ae>|%aI|%B%x01", "main").split("\x01")


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_pushed_commits_are_carried_over_one_by_one_and_a_leak_stops_them(tmp_path):
    origin, public = tmp_path / "origin.git", tmp_path / "public.git"
    for bare in (origin, public):
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    repo, clone = tmp_path / "private", tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True,
                   capture_output=True)  # fmt: skip
    _run(repo, "checkout", "-q", "-b", "main")
    _commit(repo, {"README.md": "manual\n", "public/README.md": "case study\n",
                   "src/a.py": "A = 1\n"}, "First things")  # fmt: skip
    args = dict(clone=clone, remote=str(public), home=HOME, secrets={"TT_SECRET": SECRET})

    first = pc.sync(repo, **args)
    assert first.pushed and len(first.carried) == 1
    assert first.carried[0].startswith("The project as of ")
    shown = pc.files_at(public, "main")
    assert shown["README.md"] == b"case study\n" and shown["docs/OPERATING.md"] == b"manual\n"

    _commit(repo, {"src/a.py": "A = 2\n"}, "A is two now\n\nBecause it is.")
    _commit(repo, {".vscode/settings.json": "{}\n"}, "Editor settings")
    second = pc.sync(repo, **args)
    assert second.carried == ["A is two now"] and second.skipped == 1
    log = _public_log(public)
    assert log[0].startswith(f"Dean Terrizzi <{pc.AUTHOR[1]}>|")
    assert "A is two now\n\nBecause it is.\n\nPrivate-Commit: " in log[0]
    assert pc.sync(repo, **args).carried == []  # nothing new

    _commit(repo, {"docs/x.md": f"oops {SECRET}\n"}, "Oops")
    before = _run(public, "rev-parse", "main")
    with pytest.raises(pc.Refused, match="the value of TT_SECRET from .env"):
        pc.sync(repo, **args)
    assert _run(public, "rev-parse", "main") == before  # nothing went public
    assert _run(clone, "rev-parse", "HEAD") == before  # the clone is as the public copy is
    assert (clone / "src/a.py").read_text() == "A = 2\n"

    (repo / "src/b.py").write_text("B = 1\n")
    _run(repo, "add", "-A")
    _run(repo, "commit", "-q", "-m", "Not pushed")
    with pytest.raises(pc.Refused, match="push this repository first"):
        pc.sync(repo, **args)
