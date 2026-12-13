"""The public build runs only the player's own Steam install: a library's steamapps/common/<installdir> next to the
game's app manifest; build_run_dir (where every headless copy is made) refuses anything else when it's required."""
import pytest

from yomibench import game


def _library(tmp_path, installdir="YourOnlyMoveIsHUSTLE", manifest=True):
    d = tmp_path / "steamapps" / "common" / installdir
    d.mkdir(parents=True)
    (d / game.EXE).write_bytes(b"")
    if manifest:
        (tmp_path / "steamapps" / f"appmanifest_{game.STEAM_APP_ID}.acf").write_text(
            f'"AppState"\n{{\n\t"appid"\t\t"{game.STEAM_APP_ID}"\n\t"installdir"\t\t"{installdir}"\n}}\n')
    return d


def test_a_steam_install_is_recognized_and_a_copy_is_not(tmp_path):
    assert game.steam_install_ok(_library(tmp_path / "a"))
    assert not game.steam_install_ok(_library(tmp_path / "b", manifest=False))
    copy = tmp_path / "somewhere" / "YourOnlyMoveIsHUSTLE"
    copy.mkdir(parents=True)
    assert not game.steam_install_ok(copy)


def test_when_required_only_a_steam_install_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(game, "REQUIRE_STEAM_INSTALL", True)
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / game.EXE).write_bytes(b"")
    with pytest.raises(FileNotFoundError, match="only your own Steam install"):
        game.find_game_dir(copy)
    with pytest.raises(FileNotFoundError, match="only your own Steam install"):
        game.build_run_dir(copy, tmp_path / "run")


def test_an_unsupported_game_build_warns_once(tmp_path, monkeypatch, capsys):
    from yomibench import game

    lib = tmp_path / "steamapps"
    d = lib / "common" / "YourOnlyMoveIsHUSTLE"
    d.mkdir(parents=True)
    manifest = lib / f"appmanifest_{game.STEAM_APP_ID}.acf"
    monkeypatch.delenv("YOMIBENCH_NO_BUILD_WARNING", raising=False)
    monkeypatch.setattr(game, "_warned_build", False)
    manifest.write_text(f'"AppState"\n{{\n\t"buildid"\t\t"{game.SUPPORTED_GAME["steam_build_id"]}"\n}}\n')
    assert game.warn_if_unsupported(d) is None
    manifest.write_text('"AppState"\n{\n\t"buildid"\t\t"1"\n}\n')
    assert "build 1" in game.warn_if_unsupported(d) and "supports 1.10.0" in capsys.readouterr().err
    game.warn_if_unsupported(d)
    assert capsys.readouterr().err == ""  # once per process
    monkeypatch.setenv("YOMIBENCH_NO_BUILD_WARNING", "1")
    assert game.warn_if_unsupported(d) is None


def test_build_run_dir_use_steam_toggles_steam_stub_and_appid(tmp_path):
    gdir = _library(tmp_path / "lib")
    (gdir / game.PACK).write_bytes(b"")
    run = tmp_path / "run"

    game.build_run_dir(gdir, run, user_dir_name="YomiBenchRender",
                       main_autoload=("YomiRender", "YomiRender.gd"), use_steam=True)
    assert (run / "steam_appid.txt").read_text(encoding="utf-8").strip() == game.STEAM_APP_ID
    assert "SteamStub.gd" not in (run / "override.cfg").read_text(encoding="utf-8")

    game.build_run_dir(gdir, run, user_dir_name="YomiBenchRender",
                       main_autoload=("YomiRender", "YomiRender.gd"), use_steam=False)
    assert not (run / "steam_appid.txt").exists()
    assert "SteamStub.gd" in (run / "override.cfg").read_text(encoding="utf-8")


def test_headless_processes_skip_driver_probe(monkeypatch, tmp_path):
    from pathlib import Path
    import runpy

    from yomibench import render

    # A detached graphics-driver restart would leave the launcher waiting on the wrong PID.
    class Launched(Exception):
        pass

    def intercept(args, *a, **kw):
        assert args.count("--render-compat-probe") == 1
        assert args[args.index("--audio-driver") + 1] == "Dummy"
        raise Launched

    monkeypatch.setattr(game, "port_in_use", lambda *a: False)
    monkeypatch.setattr(game, "popen_hidden", intercept)
    with pytest.raises(Launched):
        game.launch(tmp_path, 12345, None)

    pool = runpy.run_path(str(Path(__file__).parents[1] / "tools/serverpool.py"))["Pool"]
    with pytest.raises(Launched):
        pool(1, run_dir=tmp_path)

    monkeypatch.setattr(render, "LINUX", False)
    monkeypatch.setattr(render, "find_game_dir", lambda *a: tmp_path)
    monkeypatch.setattr(render, "build_run_dir", lambda *a, **kw: tmp_path)
    monkeypatch.setattr(render, "_run_hidden", intercept)
    for states in (False, True):
        with pytest.raises(Launched):
            render.render([tmp_path / "test.replay"], tmp_path, run_dir=tmp_path, states=states)
