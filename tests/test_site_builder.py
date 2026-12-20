"""End-to-end tests for src.site.builder and CLI integration."""

from __future__ import annotations

import json
import runpy
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.cli import do_updates
from src.site.builder import build_site, run_site_cli


class TestSiteBuilder:
    def test_build_site_creates_expected_outputs_and_rebuilds_cleanly(self, tmp_path: Path) -> None:
        out = tmp_path / "output"
        (out / "history").mkdir(parents=True)
        (out / "history.csv").write_text(
            "title,artists,album,inLibrary,likeStatus,duration,duration_seconds,videoId,played_at,run_id\n"
            "Track 1,Artist 1,Album 1,False,LIKE,3:00,180,v1,2026-12-19T00:00:00Z,gh-1\n",
            encoding="utf-8",
        )
        (out / "history" / "2026-12.csv").write_text(
            "title,artists,album,inLibrary,likeStatus,duration,duration_seconds,videoId,played_at,run_id\n"
            "Track 1,Artist 1,Album 1,False,LIKE,3:00,180,v1,2026-12-19T00:00:00Z,gh-1\n",
            encoding="utf-8",
        )
        (out / "liked_songs.csv").write_text(
            "title,artists,album,duration,duration_seconds,videoId,liked_at,run_id\n"
            "Track 1,Artist 1,Album 1,3:00,180,v1,2026-12-19T00:00:00Z,gh-1\n",
            encoding="utf-8",
        )

        site_dir = tmp_path / "_site"
        stale = site_dir / "stale.txt"
        site_dir.mkdir(parents=True)
        stale.write_text("remove me", encoding="utf-8")

        summary = build_site(str(out), str(site_dir))
        assert not stale.exists()
        assert summary["history_months"] == 1
        assert (site_dir / ".nojekyll").is_file()
        assert (site_dir / "index.html").is_file()
        assert (site_dir / "styles.css").is_file()
        assert (site_dir / "app.js").is_file()

        meta = json.loads((site_dir / "data" / "meta.json").read_text(encoding="utf-8"))
        assert meta["counts"]["total_plays"] == 1
        assert meta["counts"]["total_likes"] == 1
        assert meta["history_months"] == ["2026-12"]
        for shard in (
            "changes.json",
            "radar.json",
            "taste.json",
            "artists.json",
            "history/2026-12.json",
        ):
            assert (site_dir / "data" / shard).is_file()

    def test_run_site_cli_and_serve(self, tmp_path: Path) -> None:
        out = tmp_path / "output"
        out.mkdir()
        site_dir = tmp_path / "_site"

        mock_server = MagicMock()
        mock_server.serve_forever.side_effect = KeyboardInterrupt
        with patch(
            "src.site.builder.http.server.ThreadingHTTPServer", return_value=mock_server
        ) as srv_cls:
            run_site_cli(
                ["--output-dir", str(out), "--site-dir", str(site_dir), "--serve", "--port", "9123"]
            )
            srv_cls.assert_called_once()
            mock_server.serve_forever.assert_called_once()
            mock_server.server_close.assert_called_once()

    def test_cli_routes_site_without_auth(self, tmp_path: Path) -> None:
        with patch("src.site.builder.run_site_cli") as mock_cli:
            do_updates("site", ["--site-dir", str(tmp_path)])
            mock_cli.assert_called_once_with(["--site-dir", str(tmp_path)])

    def test_module_main_invokes_cli(self) -> None:
        with patch("src.site.builder.run_site_cli") as mock_cli:
            runpy.run_module("src.site", run_name="__main__")
            mock_cli.assert_called_once_with()
