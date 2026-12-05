"""Check the Arena entries the site's Submit page files on Hugging Face, and enter the ones that pass.

    HF_TOKEN=... python tools/hf_submissions.py [--repo yomibench/arena-submissions] [--house-hashes FILE] [--watch 60]

The Submit page signs a player in with Hugging Face and opens a pull request on the submissions dataset under their own
account, adding `bots/NAME/value.npz` (the value net) and optionally `bots/NAME/entry.json` ({"notes": "..."}) and
`bots/NAME/style.json` (a validated YOMI Hustle fighter style).
For every open pull request whose newest commit hasn't been checked, this:

- refuses any other change: files outside one `bots/NAME/` folder, changes to files already there, deletions, or a NAME
  that's already entered;
- reads every file's size from the Hub before downloading anything, and downloads only those paths at that commit;
- runs tools/validate_submission.py's `validate_value` (bounded loading, arrays only, a forward pass, the house check)
  with the pull request's author as the owner;
- replies on the pull request; then merges it and adds `bots/NAME/bundle.json` (the manifest, the owner and the commit)
  when the entry passed, or closes it when it didn't (the player fixes it and submits again).

Nothing in a submission is ever run. The token needs write access to the dataset only.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
REPO = "yomibench/arena-submissions"
KIND = "dataset"
NETS = ("value.npz",)
ENTRY = "entry.json"
STYLE = "style.json"
MAX_ENTRY = 4096
MAX_STYLE = 16 * 1024
MARK = "yomibench check"  # the footer of every reply, with the commit it checked
HOUSE_HASHES = "https://github.com/Stixels/yomibench/releases/download/house-hashes/house-hashes.json"

_spec = importlib.util.spec_from_file_location("validate_submission", ROOT / "tools" / "validate_submission.py")
vs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vs)


def tree(api, repo: str, rev: str) -> dict[str, tuple[str, int]]:
    """Every file at `rev`: path -> (blob id, size)."""
    out = {}
    for f in api.list_repo_tree(repo, repo_type=KIND, revision=rev, recursive=True):
        if getattr(f, "blob_id", None) is not None:
            out[f.path] = (f.blob_id, f.size)
    return out


def changes(base: dict, head: dict) -> tuple[dict[str, int], list[str]]:
    """(added path -> size, every other change) between two trees."""
    added = {p: head[p][1] for p in head if p not in base}
    other = [p for p in head if p in base and head[p][0] != base[p][0]] + [p for p in base if p not in head]
    return added, other


def entry_folder(added: dict[str, int], other: list[str], entered: set[str]) -> tuple[str | None, list[str]]:
    """The bot's name when the pull request only adds one bots/NAME/ folder with the net (and maybe entry.json / style.json)."""
    if other:
        return None, [f"a submission only adds files; this one changes or deletes {vs.q(other[0], 80)}"]
    matches = [re.fullmatch(r"bots/([^/]+)/[^/]+", p) for p in added]
    if not matches or not all(matches):
        return None, ["a submission adds one bots/NAME/ folder and nothing else"]
    names = {m.group(1) for m in matches}
    if len(names) != 1:
        return None, ["a submission adds one bots/NAME/ folder and nothing else"]
    name = names.pop()
    files = {p.split("/", 2)[2] for p in added}
    bad = []
    if files - {*NETS, ENTRY, STYLE}:
        bad.append(f"bots/{vs.q(name, 40)}/ may hold only value.npz, entry.json and style.json")
    for f in NETS:
        if f not in files:
            bad.append(f"the submission needs {f}")
    if not vs.NAME.fullmatch(name):
        bad.append("name: 1-40 of a-z 0-9 . _ -, starting and ending with a letter or digit")
    elif vs.RESERVED.fullmatch(name):
        bad.append(f"name: {vs.q(name)} is reserved (house generations, built-in bots and device names)")
    elif name in entered:
        bad.append(f"name: {vs.q(name)} is already entered; a new version needs a new name (like {name}-2)")
    for p, size in added.items():
        fname = p.split("/", 2)[2]
        limit = MAX_ENTRY if fname == ENTRY else MAX_STYLE if fname == STYLE else vs.MAX_BUNDLE
        if size > limit:
            bad.append(f"{vs.q(fname, 40)} is {size} bytes; the limit is {limit}")
    return name, bad


def read_notes(path: Path | None) -> tuple[str, list[str]]:
    if path is None:
        return "", []
    try:
        e = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "", ["entry.json isn't JSON"]
    if not isinstance(e, dict) or set(e) - {"notes"}:
        return "", ['entry.json holds only {"notes": "..."}']
    notes = e.get("notes", "")
    if not isinstance(notes, str) or len(notes) > 500:
        return "", ["notes: text, at most 500 characters"]
    return notes, []


def reply(valid: bool, name: str | None, problems: list[str], commit: str, digest: str = "") -> str:
    """The reply on a pull request. Problems sit in a code block with backticks removed, so submitted text can't close
    it, mention anyone or add links."""
    foot = f"\n\n<sub>{MARK} · commit {commit[:12]}</sub>"
    if valid:
        return (f"**Checks passed.** `{re.sub(r'[^a-z0-9._-]', '', name or '')}` is entered (digest "
                f"`{digest[:12]}`). It joins the rated games on the next schedule, and its results appear on the "
                f"site.{foot}")
    lines = [re.sub(r"\s+", " ", re.sub(r"[`\x00-\x08\x0e-\x1f]", "'", str(p)))[:300] for p in problems[:20]]
    return ("**Checks failed**, so this entry is closed. Fix these and submit again from the site:\n\n```text\n"
            + "\n".join(f"- {p}" for p in lines) + f"\n```{foot}")


def checked(details, me: str, commit: str) -> bool:
    return any(e.type == "comment" and e.author == me and f"{MARK} · commit {commit[:12]}" in (e.content or "")
               for e in details.events)


def base_of(api, repo: str, ref: str, main_ids: set[str]) -> str | None:
    """The main commit a pull request starts from: its newest commit that's also on main."""
    for c in api.list_repo_commits(repo, repo_type=KIND, revision=ref):
        if c.commit_id in main_ids:
            return c.commit_id
    return None


def check_one(api, repo: str, num: int, me: str, house: set[str], dry: bool = False) -> dict | None:
    from huggingface_hub import CommitOperationAdd, hf_hub_download

    d = api.get_discussion_details(repo, num, repo_type=KIND)
    if not d.is_pull_request or d.status != "open":
        return None
    head = api.list_repo_commits(repo, repo_type=KIND, revision=d.git_reference)[0].commit_id
    if checked(d, me, head):
        return None
    main = api.list_repo_commits(repo, repo_type=KIND, revision="main")
    base = base_of(api, repo, d.git_reference, {c.commit_id for c in main})
    main_tree = tree(api, repo, "main")
    entered = {p.split("/")[1] for p in main_tree if p.startswith("bots/")}
    head_tree = None
    added = {}
    if base is None:
        name, bad = None, ["this pull request doesn't start from the dataset's main branch"]
    else:
        head_tree = tree(api, repo, head)
        added, other = changes(tree(api, repo, base), head_tree)
        name, bad = entry_folder(added, other, entered)
    manifest = None
    if not bad:
        tmp = Path(tempfile.mkdtemp(prefix="yomibench-hf-"))
        try:
            got = {}
            for f in (*NETS, ENTRY, STYLE):
                p = f"bots/{name}/{f}"
                if f in (ENTRY, STYLE) and p not in head_tree:
                    continue
                got[f] = Path(hf_hub_download(repo, p, repo_type=KIND, revision=head, local_dir=tmp / "dl"))
            notes, bad = read_notes(got.get(ENTRY))
            if not bad:
                bad, manifest = vs.validate_value(name, d.author, got["value.npz"], notes, house=house,
                                                  entered=[{"name": n} for n in entered],
                                                  style=got.get(STYLE), style_json_only=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    valid = not bad
    out = {"pr": num, "author": d.author, "name": name, "commit": head, "valid": valid, "problems": bad}
    if dry:
        return out
    if valid:
        # Re-check the PR head right before merging so a push during validation cannot slip in unchecked content.
        cur_head = api.list_repo_commits(repo, repo_type=KIND, revision=d.git_reference)[0].commit_id
        if cur_head != head:
            return None
        api.merge_pull_request(repo, num, repo_type=KIND)
        # Verify main's tree gained only the exact checked blobs from this PR.
        after_tree = tree(api, repo, "main")
        post_added, post_other = changes(main_tree, after_tree)
        expected_blobs = {p: head_tree[p][0] for p in added}
        actual_blobs = {p: after_tree[p][0] for p in post_added}
        if post_other or actual_blobs != expected_blobs:
            raise RuntimeError(f"PR #{num} merged unexpected tree changes (other={post_other}, "
                               f"added={sorted(actual_blobs)} vs expected={sorted(expected_blobs)})")
        record = {**manifest, "owner": d.author, "submission": {"pr": num, "commit": head}}
        api.create_commit(repo, repo_type=KIND, commit_message=f"Enter {name} (#{num})",
                          operations=[CommitOperationAdd(f"bots/{name}/bundle.json",
                                                         (json.dumps(record, indent=2, sort_keys=True) + "\n")
                                                         .encode())])
        api.comment_discussion(repo, num, reply(True, name, bad, head, (manifest or {}).get("digest", "")),
                               repo_type=KIND)
    else:
        api.comment_discussion(repo, num, reply(False, name, bad, head, ""), repo_type=KIND)
        api.change_discussion_status(repo, num, "closed", repo_type=KIND)
    return out


def load_house(path: Path | None) -> set[str]:
    if path is not None:
        if not path.is_file():
            raise RuntimeError(f"house-hashes file not found: {path}")
        hashes = vs.load_house_hashes(path)
    else:
        import urllib.request

        with urllib.request.urlopen(HOUSE_HASHES, timeout=30) as r:  # the published list: hashes only
            data = json.loads(r.read(1 << 20))
        hashes = {h for h in data.get("hashes", []) if isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h)}
    if not hashes:
        raise RuntimeError("house-hashes list is empty; refusing to check submissions")
    return hashes


def note(record: dict, log: Path | None) -> None:
    """One result line: printed, and appended to `log` (for a windowless scheduled run)."""
    line = json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **record})
    print(line, flush=True)
    if log is not None:
        with log.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def run_once(api, repo: str, house: set[str], dry: bool = False, log: Path | None = None) -> list[dict]:
    if not house:
        raise ValueError("house hashes required (refusing to check with an empty house list)")
    me = api.whoami()["name"]
    done = []
    for disc in api.get_repo_discussions(repo, repo_type=KIND, discussion_type="pull_request",
                                         discussion_status="open"):
        try:
            r = check_one(api, repo, disc.num, me, house, dry)
        except Exception as e:  # one bad pull request (or a Hub hiccup) doesn't stop the others; the next pass retries
            r = {"pr": disc.num, "error": f"{type(e).__name__}: {str(e)[:200]}"}
        if r is not None:
            done.append(r)
            note(r, log)
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--house-hashes", type=Path, help="a local house-hashes.json (default: the published release asset)")
    ap.add_argument("--watch", type=float, default=0, metavar="SECONDS", help="check again every SECONDS (0: once)")
    ap.add_argument("--dry-run", action="store_true", help="report what each check finds without replying")
    ap.add_argument("--log", type=Path, help="also append every result (and a failed pass) to this file")
    a = ap.parse_args(argv)
    from huggingface_hub import HfApi

    api = HfApi()
    while True:
        try:
            run_once(api, a.repo, load_house(a.house_hashes), a.dry_run, a.log)
        except Exception as e:  # the Hub or GitHub unreachable: nothing was decided; the next pass retries
            note({"error": f"pass failed: {type(e).__name__}: {str(e)[:300]}"}, a.log)
            if not a.watch:
                return 1
        if not a.watch:
            return 0
        time.sleep(a.watch)


if __name__ == "__main__":
    sys.exit(main())
