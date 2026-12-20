import concurrent.futures

from src.meta import MetaStore, _format_human_size, file_sizes, write_api_meta


def test_format_human_size():
    assert _format_human_size(0) == "0B"
    assert _format_human_size(512) == "512B"
    assert _format_human_size(1536) == "1.5K"
    assert _format_human_size(20480) == "20K"
    assert _format_human_size(2 * 1024**2) == "2.0M"
    assert _format_human_size(3 * 1024**3) == "3.0G"
    assert _format_human_size(2 * 1024**4) == "2.0T"
    assert _format_human_size(15 * 1024**4) == "15T"


def test_file_sizes_handles_spaces_shell_chars_empty_and_multichunk(tmp_path):
    empty_file = tmp_path / "empty.csv"
    empty_file.write_bytes(b"")
    assert file_sizes(str(empty_file)) == {"lines": 0, "size": "0B"}

    tricky_file = tmp_path / "bad file; echo PWNED.csv"
    tricky_file.write_text("col1,col2\n1,2\n", encoding="utf-8")
    assert file_sizes(str(tricky_file)) == {"lines": 2, "size": "14B"}

    # > 65536 bytes to exercise multi-chunk binary read loop
    large_file = tmp_path / "large file.csv"
    large_file.write_bytes((b"a" * 1023 + b"\n") * 70)
    res = file_sizes(str(large_file))
    assert res["lines"] == 70
    assert res["size"] == "70K"


def test_metastore_thread_safety_snapshot_and_reset():
    MetaStore.reset()
    try:

        def worker(idx: int) -> None:
            MetaStore.get("concurrent_test").add(f"k{idx}", idx)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(worker, range(200)))

        store = MetaStore.get("concurrent_test")
        snap = store.snapshot()
        assert len(snap) == 200
        assert snap["k0"] == 0
        assert snap["k199"] == 199

        # Mutating returned snapshot does not mutate store internal dict
        snap["extra"] = "ignored"
        assert "extra" not in store.snapshot()
    finally:
        MetaStore.reset()


def test_write_api_meta(tmp_path, monkeypatch):
    MetaStore.reset()
    written = {}
    monkeypatch.setattr("src.meta.write_file", lambda p, c: written.__setitem__(p, c))
    MetaStore.get("api").add("get_history", {"method": "get_history", "records_length": 5})

    write_api_meta()
    assert "tmp/step_output/api_info.md" in written
    assert "get_history" in written["tmp/step_output/api_info.md"]
    MetaStore.reset()


def test_write_readme_includes_taste_quick_link(monkeypatch):
    written = {}
    monkeypatch.setattr("src.meta.write_files_index", lambda: None)
    monkeypatch.setattr("src.meta.build_readme_charts_markdown", lambda _p: "")
    monkeypatch.setattr(
        "src.meta.write_output_file", lambda name, content: written.__setitem__(name, content)
    )

    from src.meta import write_readme

    write_readme()
    assert "https://jwenerd.github.io/ytm-dl/" in written["README.md"]
    assert "[🌐 Live Site](https://jwenerd.github.io/ytm-dl/)" in written["README.md"]
    assert "[🎨 Taste](TASTE.md)" in written["README.md"]


def test_markdown_escape_cell_and_ascii_bar():
    from src.markdown import ascii_bar, escape_cell

    assert escape_cell("A | B") == "A \\| B"
    assert escape_cell("Line 1\r\nLine 2\nLine | 3") == "Line 1 Line 2 Line \\| 3"
    assert ascii_bar(0.0) == "[----------]"
    assert ascii_bar(0.5) == "[#####-----]"
    assert ascii_bar(0.99) == "[#########-]"
    assert ascii_bar(1.0) == "[##########]"
    assert ascii_bar(0.5, width=0) == "[]"
    assert ascii_bar(float("nan")) == "[]"


def test_meta_output_write_files_uses_yaml_safe_dump(tmp_path, monkeypatch):
    from src.meta import MetaOutput
    from src.util import yaml_safe_load

    csv_file = tmp_path / "history.csv"
    csv_file.write_text("title,videoId\nSong A,vid1\n", encoding="utf-8")
    written = {}

    monkeypatch.setattr("src.meta.output_path", lambda name="": str(tmp_path / name))
    monkeypatch.setattr(
        "src.meta.write_output_file", lambda name, content: written.__setitem__(name, content)
    )

    meta = MetaOutput("history", {"Sync": {"last_sync_at": "2026-12-02T00:00:00Z"}})
    meta.add_meta("EmptySection", {})
    meta.write_files()

    assert "meta/history" in written
    parsed = yaml_safe_load(written["meta/history"])
    assert parsed["Sync"] == {"last_sync_at": "2026-12-02T00:00:00Z"}
    assert parsed["CSV File"] == {"lines": 2, "size": "26B"}
    assert "EmptySection" not in parsed


def test_write_meta_toggles_has_updates_sentinel(tmp_path, monkeypatch):
    from src.changes import ChangeTracker
    from src.meta import write_meta

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("src.meta.write_readme", lambda: None)
    monkeypatch.setattr("src.meta.write_auth_meta", lambda: None)
    monkeypatch.setattr("src.meta.write_api_meta", lambda: None)
    monkeypatch.setattr(ChangeTracker, "write_commit_message", classmethod(lambda cls, **_kw: ""))
    monkeypatch.setattr(ChangeTracker, "format_commit_message", classmethod(lambda cls, **_kw: ""))

    sentinel = tmp_path / "tmp" / "has_updates"
    assert not sentinel.exists()

    write_meta(updated=True, run_option="frequent")
    assert sentinel.read_text(encoding="utf-8") == "1\n"

    # Non-update run removes stale sentinel
    write_meta(updated=False, run_option="frequent")
    assert not sentinel.exists()

    # Calling again with updated=False stays clean when sentinel is already absent
    write_meta(updated=False, run_option="frequent")
    assert not sentinel.exists()
