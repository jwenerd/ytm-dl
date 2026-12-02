import sys
from unittest.mock import MagicMock

import pytest

from src import cli
from src.api import AuthenticationExpiredError
from src.changes import ChangeTracker


def test_ytmusic_to_file(monkeypatch):
    mock_perform = MagicMock(return_value=([{"videoId": "v1"}], {"API": {}}))
    monkeypatch.setattr("src.cli.ApiMethod", lambda method: MagicMock(perform=mock_perform))
    mock_write = MagicMock(return_value="history")
    monkeypatch.setattr("src.cli.Output", lambda f, r, m: MagicMock(write_files=mock_write))

    assert cli.ytmusic_to_file("history") == "history"
    mock_perform.assert_called_once()
    mock_write.assert_called_once()


def test_do_search_suggestions(monkeypatch):
    monkeypatch.setattr("src.cli.suggest_search", lambda ch: [ch, [f"{ch}1"]])
    captured = {}

    def fake_update(res):
        captured.update(res)
        return "search/suggest_by_letter"

    monkeypatch.setattr("src.cli.update_search_suggestions", fake_update)
    assert cli.do_search_suggestions() == "search/suggest_by_letter"
    assert len(captured) == 26
    assert captured["a"] == ["a1"]


def test_main_and_invalid_option(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["bogus"])
    assert exc.value.code == 1
    out = capsys.readouterr().out
    assert "Option must be" in out
    assert "given: bogus" in out

    with pytest.raises(SystemExit) as exc2:
        cli.main([])
    assert exc2.value.code == 1


def test_do_updates_subcommand_delegation(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["ytm-dl.py", "milestones", "--backfill"])
    ms_mock = MagicMock()
    monkeypatch.setattr("src.reports.milestones.run_milestones_cli", ms_mock)
    cli.do_updates("milestones")
    ms_mock.assert_called_once_with(["--backfill"])

    enrich_mock = MagicMock()
    monkeypatch.setattr("src.reports.artist_tags.run_enrich_cli", enrich_mock)
    cli.do_updates("enrich", ["--all"])
    enrich_mock.assert_called_once_with(["--all"])

    mail_mock = MagicMock()
    monkeypatch.setattr("src.reports.mailer.run_mail_cli", mail_mock)
    cli.do_updates("mail", ["--dry-run"])
    mail_mock.assert_called_once_with(["--dry-run"])

    taste_mock = MagicMock()
    monkeypatch.setattr("src.reports.taste.run_taste_cli", taste_mock)
    cli.do_updates("taste", ["--output-dir", "output"])
    taste_mock.assert_called_once_with(["--output-dir", "output"])


def test_do_updates_report_subcommand(monkeypatch, capsys):
    monkeypatch.setattr("src.reports.rotator.run_reports", lambda **_kw: ["daily", "weekly"])
    cli.do_updates("report", ["all"])
    assert "Generated AI listening report(s): daily, weekly" in capsys.readouterr().out

    monkeypatch.setattr("src.reports.rotator.run_reports", lambda **_kw: [])
    cli.do_updates("report", [])
    assert "No reports due for generation." in capsys.readouterr().out


def test_do_updates_auth_expired_and_valid(monkeypatch, capsys):
    reported = []
    monkeypatch.setattr("src.cli.report_auth_failure", reported.append)
    monkeypatch.setattr(
        "src.cli.validate_auth",
        lambda: (_ for _ in ()).throw(AuthenticationExpiredError("expired")),
    )
    with pytest.raises(SystemExit) as exc:
        cli.do_updates("auth", [])
    assert exc.value.code == 1
    assert len(reported) == 1

    write_auth_mock = MagicMock()
    monkeypatch.setattr("src.meta.write_auth_meta", write_auth_mock)
    monkeypatch.setattr(
        "src.cli.validate_auth",
        lambda: {
            "auth_type": "browser.json",
            "captured_at": "2026-11-28 00:00:00Z",
            "age": "1h old",
            "sample_count": 1,
        },
    )
    cli.do_updates("auth", [])
    out = capsys.readouterr().out
    assert "Session Captured: 2026-11-28 00:00:00Z (1h old)" in out
    write_auth_mock.assert_called_once()

    monkeypatch.setattr(
        "src.cli.validate_auth",
        lambda: {"auth_type": "oauth.json", "sample_count": 1},
    )
    cli.do_updates("auth", [])
    out2 = capsys.readouterr().out
    assert "Auth Mode:        oauth.json" in out2
    assert "Session Captured:" not in out2


def test_do_updates_mixes_and_home(monkeypatch):
    monkeypatch.setattr("src.cli.validate_auth", lambda: {"valid": True})
    monkeypatch.setattr("src.cli.ApiMethod.save_api_artifact", MagicMock())
    write_meta_mock = MagicMock()
    monkeypatch.setattr("src.cli.write_meta", write_meta_mock)

    mixes_mock = MagicMock()
    monkeypatch.setattr("src.cli.sync_all_mood_mixes", mixes_mock)
    cli.do_updates("mixes", [])
    mixes_mock.assert_called_once()
    write_meta_mock.assert_called_with(False, run_option="mixes")

    home_mock = MagicMock()
    monkeypatch.setattr("src.cli.sync_all_home_shelves", home_mock)
    cli.do_updates("home", [])
    home_mock.assert_called_once()
    write_meta_mock.assert_called_with(False, run_option="home")


def test_do_updates_frequent_and_all_flows(monkeypatch, capsys):
    monkeypatch.setattr("src.cli.validate_auth", lambda: {"valid": True})
    monkeypatch.setattr("src.cli.ApiMethod.save_api_artifact", MagicMock())
    write_meta_mock = MagicMock()
    monkeypatch.setattr("src.cli.write_meta", write_meta_mock)
    monkeypatch.setattr("src.cli.do_search_suggestions", lambda: "search/suggest_by_letter")
    monkeypatch.setattr("src.cli._load_shared_home_feed", lambda: ({}, []))
    monkeypatch.setattr("src.cli.sync_all_mood_mixes", MagicMock())
    monkeypatch.setattr("src.cli.sync_all_home_shelves", MagicMock())

    # 1. Full 'all' run with tagged artists, discovery hits, milestones unlocked, and report generated
    monkeypatch.setattr("src.cli.ytmusic_to_file", lambda f: f if f == "history" else None)
    monkeypatch.setattr(
        "src.reports.artist_tags.enrich_artist_tags",
        lambda **_kw: {"tagged": 3, "remaining": 0, "total_cached": 10},
    )
    monkeypatch.setattr(
        "src.reports.taste.sync_taste",
        lambda **_kw: {"updated": True, "tagged_artists": 10, "windows_rendered": 4},
    )
    monkeypatch.setattr(
        "src.reports.discovery.sync_discovery",
        lambda **_kw: {
            "changed": True,
            "new_hits": 2,
            "new_badges": 1,
            "radar_hits": 2,
            "radar_likes": 0,
            "shelf_hits": 0,
        },
    )
    monkeypatch.setattr(
        "src.reports.milestones.sync_milestones",
        lambda **_kw: {"newly_unlocked": 2, "total_unlocked": 5, "obsessions_count": 1},
    )
    monkeypatch.setattr("src.reports.rotator.run_reports", lambda **_kw: ["daily", "weekly"])
    written_files = {}
    monkeypatch.setattr("src.util.write_file", lambda p, c: written_files.__setitem__(p, c))

    cli.do_updates("all", [])
    labels = [r.label for r in ChangeTracker.get_changes()]
    assert "Artist Tags" in labels
    assert "Taste Profile" in labels
    assert "Discovery Hits" in labels
    assert "Milestones" in labels
    assert "Listening Reports" in labels
    assert written_files["tmp/reports_generated.txt"] == "daily\nweekly\n"
    write_meta_mock.assert_called_with(True, run_option="all")

    # 2. Frequent run hitting warning exception paths and write_file failure
    monkeypatch.setattr("src.cli.ytmusic_to_file", lambda f: f if f == "history" else None)
    monkeypatch.setattr(
        "src.reports.discovery.sync_discovery",
        lambda **_kw: (_ for _ in ()).throw(RuntimeError("disc boom")),
    )
    monkeypatch.setattr(
        "src.reports.milestones.sync_milestones",
        lambda **_kw: (_ for _ in ()).throw(RuntimeError("ms boom")),
    )
    monkeypatch.setattr("src.reports.rotator.run_reports", lambda **_kw: ["daily"])
    monkeypatch.setattr(
        "src.util.write_file",
        lambda _p, _c: (_ for _ in ()).throw(OSError("disk full")),
    )
    cli.do_updates("frequent", [])
    out = capsys.readouterr().out
    assert "Warning: Failed to sync discovery: disc boom" in out
    assert "Warning: Failed to sync milestones: ms boom" in out
    assert "Warning: Failed to refresh milestones after daily report: ms boom" in out

    # 3. All run hitting artist_tags & run_reports exception warning paths
    monkeypatch.setattr("src.cli.ytmusic_to_file", lambda _f: None)
    monkeypatch.setattr("os.path.isfile", lambda _p: True)
    monkeypatch.setattr(
        "src.reports.discovery.sync_discovery",
        lambda **_kw: {"changed": False, "new_hits": 0, "new_badges": 0},
    )
    monkeypatch.setattr(
        "src.reports.artist_tags.enrich_artist_tags",
        lambda **_kw: (_ for _ in ()).throw(RuntimeError("tags boom")),
    )
    monkeypatch.setattr(
        "src.reports.taste.sync_taste",
        lambda **_kw: (_ for _ in ()).throw(RuntimeError("taste boom")),
    )
    monkeypatch.setattr(
        "src.reports.rotator.run_reports",
        lambda **_kw: (_ for _ in ()).throw(RuntimeError("reports boom")),
    )
    cli.do_updates("all", [])
    out2 = capsys.readouterr().out
    assert "Warning: Failed to enrich artist tags: tags boom" in out2
    assert "Warning: Failed to sync taste profile: taste boom" in out2
    assert "Warning: Failed to evaluate listening reports: reports boom" in out2

    # 4. Frequent run updating only liked_songs still triggers sync_milestones
    ms_mock = MagicMock(
        return_value={"newly_unlocked": 1, "total_unlocked": 1, "obsessions_count": 0}
    )
    monkeypatch.setattr("src.cli.ytmusic_to_file", lambda f: f if f == "liked_songs" else None)
    monkeypatch.setattr("os.path.isfile", lambda _p: True)
    monkeypatch.setattr(
        "src.reports.discovery.sync_discovery",
        lambda **_kw: {"changed": False, "new_hits": 0, "new_badges": 0},
    )
    monkeypatch.setattr("src.reports.milestones.sync_milestones", ms_mock)
    monkeypatch.setattr("src.reports.rotator.run_reports", lambda **_kw: [])
    from src.reports.context import PostSyncContext

    cli.do_updates("frequent", [])
    ms_mock.assert_called_once()
    assert ms_mock.call_args.kwargs["output_dir"] == "output"
    assert isinstance(ms_mock.call_args.kwargs["shared_context"], PostSyncContext)


def test_load_shared_home_feed(monkeypatch):
    fake_client = object()
    monkeypatch.setattr("src.cli.get_thread_client", lambda: fake_client)
    monkeypatch.setattr(
        "src.cli.fetch_home_browse", lambda c: {"client": c is fake_client, "ok": True}
    )
    monkeypatch.setattr(
        "src.cli.fetch_rich_home_sections",
        lambda _c, limit=50, home_response=None: [{"title": "Quick picks", "raw": home_response}],
    )
    raw, sections = cli._load_shared_home_feed()
    assert raw == {"client": True, "ok": True}
    assert sections[0]["title"] == "Quick picks"
    assert sections[0]["raw"] is raw
