"""The Hugging Face entry checker's rules: which pull requests count as an entry, and what its replies can show."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("hf_submissions",
                                              Path(__file__).resolve().parents[1] / "tools" / "hf_submissions.py")
hs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hs)

BASE = {".gitattributes": ("a", 10), "bots/old-bot/value.npz": ("b", 100), "bots/old-bot/bundle.json": ("c", 100)}


def entry(*files, sizes=None):
    head = dict(BASE)
    for f in files:
        head[f] = ("new-" + f, (sizes or {}).get(f, 1000))
    return hs.entry_folder(*hs.changes(BASE, head), entered={"old-bot"})


def test_an_entry_only_adds_one_bot_folder_with_value_net():
    assert entry("bots/my-bot/value.npz") == ("my-bot", [])
    assert entry("bots/my-bot/value.npz", "bots/my-bot/entry.json") == ("my-bot", [])
    assert entry("bots/my-bot/value.npz", "bots/my-bot/style.json") == ("my-bot", [])
    assert entry("bots/my-bot/value.npz", "bots/my-bot/entry.json", "bots/my-bot/style.json") == ("my-bot", [])
    assert entry("bots/my-bot/entry.json")[1] == ["the submission needs value.npz"]
    assert entry("bots/my-bot/value.npz", "README.md")[1] == ["a submission adds one bots/NAME/ folder and nothing else"]
    assert entry("bots/my-bot/value.npz", "bots/README")[1] == ["a submission adds one bots/NAME/ folder and nothing else"]
    assert entry("bots/a/value.npz", "bots/b/value.npz")[1] == ["a submission adds one bots/NAME/ folder and nothing else"]
    assert any("may hold only" in b for b in entry("bots/my-bot/value.npz", "bots/my-bot/policy.npz")[1])
    assert any("already entered" in b for b in entry("bots/old-bot/entry.json")[1])
    assert any("name:" in b for b in entry("bots/My_Bot!/value.npz")[1])
    assert any("name:" in b for b in entry("bots/my-bot\n/value.npz")[1])
    assert any("reserved" in b for b in entry("bots/nul/value.npz")[1])
    big = entry("bots/my-bot/value.npz", sizes={"bots/my-bot/value.npz": 30 << 20})[1]
    assert any("the limit is" in b for b in big)
    big_style = entry("bots/my-bot/value.npz", "bots/my-bot/style.json",
                      sizes={"bots/my-bot/style.json": hs.MAX_STYLE + 1})[1]
    assert any("style.json" in b and "the limit is" in b for b in big_style)


def test_an_entry_never_changes_or_deletes_what_is_there():
    head = {**BASE, "bots/old-bot/value.npz": ("changed", 100), "bots/new/value.npz": ("x", 1)}
    name, bad = hs.entry_folder(*hs.changes(BASE, head), entered={"old-bot"})
    assert name is None and "changes or deletes" in bad[0]
    head = {k: v for k, v in BASE.items() if k != ".gitattributes"}
    assert "changes or deletes" in hs.entry_folder(*hs.changes(BASE, head), entered=set())[1][0]


def test_replies_name_the_commit_and_keep_submitted_text_in_its_block():
    ok = hs.reply(True, "my-bot`<b>", [], "abcdef1234567890", "f" * 64)
    assert "`my-botb`" in ok and "commit abcdef123456" in ok and "Checks passed" in ok
    evil = "x\n```\n@everyone [click](https://evil.example)"
    bad = hs.reply(False, None, [evil], "abcdef1234567890")
    assert bad.count("```") == 2 and "\n@everyone" not in bad and "Checks failed" in bad


def test_notes_come_only_from_a_small_entry_json(tmp_path):
    p = tmp_path / "entry.json"
    p.write_text('{"notes": "two days on one PC"}', encoding="utf-8")
    assert hs.read_notes(p) == ("two days on one PC", [])
    p.write_text('{"notes": "x", "settings": {"prune_k": 4}}', encoding="utf-8")
    assert hs.read_notes(p)[1] == ['entry.json holds only {"notes": "..."}']
    p.write_text("not json", encoding="utf-8")
    assert hs.read_notes(p)[1] == ["entry.json isn't JSON"]
    assert hs.read_notes(None) == ("", [])


def test_zip_bomb_trailing_padding_is_refused(tmp_path):
    import io
    import zipfile
    import numpy as np

    buf = io.BytesIO()
    np.save(buf, np.zeros((1,), dtype=np.float32))
    padded = buf.getvalue() + (b"\x00" * 4096)
    zpath = tmp_path / "bomb.npz"
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("w1.npy", padded)
    bad = hs.vs.check_net_file(zpath)
    assert bad and "size doesn't match its numpy header" in bad[0]


def test_error_messages_never_leak_temp_paths(tmp_path):
    import json
    import numpy as np

    val = tmp_path / "value.npz"
    pol = tmp_path / "policy.npz"
    np.savez(val, meta=np.array(json.dumps({"features": 99})), w1=np.zeros((2, 2), np.float32))
    np.savez(pol, meta=np.array(json.dumps({"policy_features": 3})), w1=np.zeros((2, 2), np.float32))
    bad, manifest = hs.vs.validate_nets("my-bot", "tester", val, pol)
    assert bad and manifest is None
    assert str(tmp_path) not in " ".join(bad) and tmp_path.as_posix() not in " ".join(bad)


def test_house_hashes_refuses_missing_or_empty(tmp_path):
    import pytest

    with pytest.raises(RuntimeError, match="not found"):
        hs.load_house(tmp_path / "missing.json")
    empty = tmp_path / "empty.json"
    empty.write_text('{"hashes": []}', encoding="utf-8")
    with pytest.raises(RuntimeError, match="empty"):
        hs.load_house(empty)
    with pytest.raises(ValueError, match="house hashes required"):
        hs.run_once(None, "r", set())


def test_check_one_aborts_if_head_moves_and_comments_after_merge(monkeypatch, tmp_path):
    from types import SimpleNamespace

    events = []
    head_commits = ["head1", "head2"]  # moves before merge

    class FakeApi:
        def __init__(self, moving: bool):
            self.moving = moving
            self.calls = 0
            self.merged = False

        def get_discussion_details(self, repo, num, repo_type):
            return SimpleNamespace(is_pull_request=True, status="open", git_reference="refs/pr/1",
                                   author="alice", events=[])

        def list_repo_commits(self, repo, repo_type, revision):
            if revision == "main":
                return [SimpleNamespace(commit_id="base0")]
            self.calls += 1
            cid = head_commits[min(self.calls - 1, 1)] if self.moving else "head1"
            return [SimpleNamespace(commit_id=cid), SimpleNamespace(commit_id="base0")]

        def list_repo_tree(self, repo, repo_type, revision, recursive=True):
            if revision == "base0" or (revision == "main" and not self.merged):
                return [SimpleNamespace(path=".gitattributes", blob_id="b0", size=10)]
            return [SimpleNamespace(path=".gitattributes", blob_id="b0", size=10),
                    SimpleNamespace(path="bots/my-bot/value.npz", blob_id="b1", size=100)]

        def merge_pull_request(self, repo, num, repo_type):
            self.merged = True
            events.append("merge")

        def create_commit(self, repo, repo_type, commit_message, operations):
            events.append("bundle")

        def comment_discussion(self, repo, num, text, repo_type):
            events.append("comment")

    import sys

    dummy_val = tmp_path / "value.npz"
    dummy_val.write_bytes(b"x")
    fake_hf = SimpleNamespace(
        CommitOperationAdd=lambda path, data: (path, data),
        hf_hub_download=lambda *a, **kw: str(dummy_val),
    )
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hf)
    monkeypatch.setattr(hs.vs, "validate_value", lambda *a, **kw: ([], {"name": "my-bot", "digest": "a" * 64}))

    # Moving head aborts without merging or commenting.
    res = hs.check_one(FakeApi(moving=True), "r", 1, "me", {"0" * 64})
    assert res is None and events == []

    # Stable head merges + writes bundle.json BEFORE posting "Checks passed".
    res2 = hs.check_one(FakeApi(moving=False), "r", 1, "me", {"0" * 64})
    assert res2 is not None and res2["valid"] is True
    assert events == ["merge", "bundle", "comment"]

    # Unexpected post-merge tree raises RuntimeError before bundle.json or "Checks passed".
    import pytest

    class TamperedApi(FakeApi):
        def list_repo_tree(self, repo, repo_type, revision, recursive=True):
            if revision == "main" and self.merged:
                return [SimpleNamespace(path=".gitattributes", blob_id="b0", size=10),
                        SimpleNamespace(path="bots/my-bot/value.npz", blob_id="SWAPPED", size=100)]
            return super().list_repo_tree(repo, repo_type, revision, recursive)

    events.clear()
    with pytest.raises(RuntimeError, match="unexpected tree changes"):
        hs.check_one(TamperedApi(moving=False), "r", 1, "me", {"0" * 64})
    assert events == ["merge"]


def test_botfile_pack_and_split_are_cross_os_deterministic(tmp_path, monkeypatch):
    import hashlib
    import zipfile
    import numpy as np
    from yomibench import botfile

    v = tmp_path / "v.npz"
    p = tmp_path / "p.npz"
    np.savez(v, meta=np.array('{"features": 4}'), w=np.zeros((2, 2), dtype=np.float32))
    np.savez(p, meta=np.array('{"features": 3, "policy_features": 1}'), w=np.zeros((2, 2), dtype=np.float32))
    b1 = botfile.pack(v, p, tmp_path / "b1.npz")
    s1 = botfile.split(b1, tmp_path / "s1")

    orig_init = zipfile.ZipInfo.__init__

    def fake_win_init(self, *a, **k):
        orig_init(self, *a, **k)
        self.create_system = 0
        self.external_attr = 0

    monkeypatch.setattr(zipfile.ZipInfo, "__init__", fake_win_init)
    b2 = botfile.pack(v, p, tmp_path / "b2.npz")
    s2 = botfile.split(b2, tmp_path / "s2")
    assert hashlib.sha256(b1.read_bytes()).hexdigest() == hashlib.sha256(b2.read_bytes()).hexdigest()
    assert hashlib.sha256(s1["value"].read_bytes()).hexdigest() == hashlib.sha256(s2["value"].read_bytes()).hexdigest()
    assert hashlib.sha256(s1["policy"].read_bytes()).hexdigest() == hashlib.sha256(s2["policy"].read_bytes()).hexdigest()


def test_check_one_passes_style_json_only_and_records_style_in_bundle(monkeypatch, tmp_path):
    import json
    import sys
    from types import SimpleNamespace

    seen = {}
    commits = []

    class StyleApi:
        def __init__(self):
            self.merged = False

        def get_discussion_details(self, repo, num, repo_type):
            return SimpleNamespace(is_pull_request=True, status="open", git_reference="refs/pr/2",
                                   author="alice", events=[])

        def list_repo_commits(self, repo, repo_type, revision):
            if revision == "main":
                return [SimpleNamespace(commit_id="base0")]
            return [SimpleNamespace(commit_id="head1"), SimpleNamespace(commit_id="base0")]

        def list_repo_tree(self, repo, repo_type, revision, recursive=True):
            if revision == "base0" or (revision == "main" and not self.merged):
                return [SimpleNamespace(path=".gitattributes", blob_id="b0", size=10)]
            return [SimpleNamespace(path=".gitattributes", blob_id="b0", size=10),
                    SimpleNamespace(path="bots/styled-bot/value.npz", blob_id="b1", size=100),
                    SimpleNamespace(path="bots/styled-bot/style.json", blob_id="b2", size=80)]

        def merge_pull_request(self, repo, num, repo_type):
            self.merged = True

        def create_commit(self, repo, repo_type, commit_message, operations):
            commits.extend(operations)

        def comment_discussion(self, repo, num, text, repo_type):
            pass

    val = tmp_path / "value.npz"
    val.write_bytes(b"v")
    st = tmp_path / "style.json"
    st.write_text('{"character_color": "#ff0000"}', encoding="utf-8")

    def fake_dl(repo, path, **kw):
        return str(st if path.endswith("style.json") else val)

    monkeypatch.setitem(sys.modules, "huggingface_hub",
                        SimpleNamespace(CommitOperationAdd=lambda path, data: (path, data), hf_hub_download=fake_dl))

    def fake_validate(name, owner, value, notes, **kw):
        seen["style"] = kw.get("style")
        seen["style_json_only"] = kw.get("style_json_only")
        return [], {"name": name, "digest": "a" * 64, "style": {"file": "style.json", "character_color": "#ff0000"}}

    monkeypatch.setattr(hs.vs, "validate_value", fake_validate)
    res = hs.check_one(StyleApi(), "r", 2, "me", {"0" * 64})
    assert res["valid"] is True
    assert seen["style"] == st and seen["style_json_only"] is True
    assert len(commits) == 1 and commits[0][0] == "bots/styled-bot/bundle.json"
    bundle = json.loads(commits[0][1].decode("utf-8"))
    assert bundle["style"]["character_color"] == "#ff0000"
