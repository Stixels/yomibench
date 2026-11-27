"""The Hugging Face entry checker's rules: which pull requests count as an entry, and what its replies can show."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("hf_submissions",
                                              Path(__file__).resolve().parents[1] / "tools" / "hf_submissions.py")
hs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hs)

BASE = {".gitattributes": ("a", 10), "bots/old-bot/bot.npz": ("b", 100), "bots/old-bot/bundle.json": ("c", 100)}


def entry(*files, sizes=None):
    head = dict(BASE)
    for f in files:
        head[f] = ("new-" + f, (sizes or {}).get(f, 1000))
    return hs.entry_folder(*hs.changes(BASE, head), entered={"old-bot"})


def test_an_entry_only_adds_one_bot_folder_with_both_nets():
    assert entry("bots/my-bot/bot.npz") == ("my-bot", [])
    assert entry("bots/my-bot/bot.npz", "bots/my-bot/entry.json") == ("my-bot", [])
    assert entry("bots/my-bot/entry.json")[1] == ["the submission needs bot.npz"]
    assert entry("bots/my-bot/bot.npz", "README.md")[1] == ["a submission adds one bots/NAME/ folder and nothing else"]
    assert entry("bots/a/bot.npz", "bots/b/bot.npz")[1] == ["a submission adds one bots/NAME/ folder and nothing else"]
    assert any("may hold only" in b for b in entry("bots/my-bot/bot.npz", "bots/my-bot/value.npz")[1])
    assert any("already entered" in b for b in entry("bots/old-bot/entry.json")[1])
    assert any("name:" in b for b in entry("bots/My_Bot!/bot.npz")[1])
    big = entry("bots/my-bot/bot.npz", sizes={"bots/my-bot/bot.npz": 30 << 20})[1]
    assert any("the limit is" in b for b in big)


def test_an_entry_never_changes_or_deletes_what_is_there():
    head = {**BASE, "bots/old-bot/bot.npz": ("changed", 100), "bots/new/bot.npz": ("x", 1)}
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
