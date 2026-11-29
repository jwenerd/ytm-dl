import os
import tempfile
from datetime import UTC, datetime

import yaml

from src.mapping import MoodMixTrackSchema
from src.mood_mixes import (
    discover_chip_supermixes,
    discover_home_core_mixes,
    discover_mood_chips,
    fetch_and_merge_mix,
    is_supermix_or_core_mix,
    merge_catalog_tracks,
    read_existing_catalog,
    slugify,
    sync_all_mood_mixes,
)


def test_slugify():
    assert slugify("Feel good") == "feel_good"
    assert slugify("Chill Supermix") == "chill_supermix"
    assert slugify("  Focus  Supermix!  ") == "focus_supermix"
    assert slugify("Discover Mix") == "discover_mix"


def test_is_supermix_or_core_mix():
    # True cases
    assert is_supermix_or_core_mix("Chill Supermix") is True
    assert is_supermix_or_core_mix("Focus Supermix") is True
    assert is_supermix_or_core_mix("My Supermix") is True
    assert is_supermix_or_core_mix("Discover Mix") is True
    assert is_supermix_or_core_mix("New Release Mix") is True
    assert is_supermix_or_core_mix("Replay Mix") is True
    assert is_supermix_or_core_mix("Archive Mix") is True
    assert is_supermix_or_core_mix("Energy Supermix") is True

    # False cases (transient numbered sub-mixes or non-core mixes)
    assert is_supermix_or_core_mix("Chill Mix 1") is False
    assert is_supermix_or_core_mix("Chill Mix 2") is False
    assert is_supermix_or_core_mix("Focus Mix 3") is False
    assert is_supermix_or_core_mix("Ambient Techno Mix") is False


def test_mood_mix_track_schema():
    schema = MoodMixTrackSchema()
    assert schema.keys == [
        "videoId",
        "title",
        "artists",
        "album",
        "duration",
        "duration_seconds",
        "first_seen",
        "last_seen",
        "times_recommended",
        "latest_position",
        "likeStatus",
        "inLibrary",
    ]


def test_discover_mood_chips():
    class MockClient:
        def _send_request(self, endpoint, body):
            return {
                "contents": {
                    "singleColumnBrowseResultsRenderer": {
                        "tabs": [
                            {
                                "tabRenderer": {
                                    "content": {
                                        "sectionListRenderer": {
                                            "header": {
                                                "chipCloudRenderer": {
                                                    "chips": [
                                                        {
                                                            "chipCloudChipRenderer": {
                                                                "text": {
                                                                    "runs": [{"text": "Podcasts"}]
                                                                },
                                                                "navigationEndpoint": {
                                                                    "browseEndpoint": {
                                                                        "params": "param_pod"
                                                                    }
                                                                },
                                                            }
                                                        },
                                                        {
                                                            "chipCloudChipRenderer": {
                                                                "text": {
                                                                    "runs": [{"text": "Relax"}]
                                                                },
                                                                "navigationEndpoint": {
                                                                    "browseEndpoint": {
                                                                        "params": "param_relax"
                                                                    }
                                                                },
                                                            }
                                                        },
                                                        {
                                                            "chipCloudChipRenderer": {
                                                                "text": {
                                                                    "runs": [{"text": "Focus"}]
                                                                },
                                                                "navigationEndpoint": {
                                                                    "browseEndpoint": {
                                                                        "params": "param_focus"
                                                                    }
                                                                },
                                                            }
                                                        },
                                                    ]
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        ]
                    }
                }
            }

    client = MockClient()
    chips = discover_mood_chips(client)
    assert len(chips) == 2
    assert chips == [("Relax", "param_relax"), ("Focus", "param_focus")]


def test_discover_chip_supermixes_filters_only_supermix():
    class MockClient:
        def _send_request(self, endpoint, body):
            return {
                "contents": {
                    "singleColumnBrowseResultsRenderer": {
                        "tabs": [
                            {
                                "tabRenderer": {
                                    "content": {
                                        "sectionListRenderer": {
                                            "contents": [
                                                {
                                                    "musicCarouselShelfRenderer": {
                                                        "header": {
                                                            "musicCarouselShelfBasicHeaderRenderer": {
                                                                "title": {
                                                                    "runs": [
                                                                        {"text": "Mixed for you"}
                                                                    ]
                                                                }
                                                            }
                                                        },
                                                        "contents": [
                                                            {
                                                                "musicTwoRowItemRenderer": {
                                                                    "title": {
                                                                        "runs": [
                                                                            {"text": "Chill Mix 1"}
                                                                        ]
                                                                    },
                                                                    "navigationEndpoint": {
                                                                        "browseEndpoint": {
                                                                            "browseId": "VLRDTMAK_123"
                                                                        }
                                                                    },
                                                                }
                                                            },
                                                            {
                                                                "musicTwoRowItemRenderer": {
                                                                    "title": {
                                                                        "runs": [
                                                                            {
                                                                                "text": "Chill Supermix"
                                                                            }
                                                                        ]
                                                                    },
                                                                    "subtitle": {
                                                                        "runs": [
                                                                            {
                                                                                "text": "Artist C, Artist D"
                                                                            }
                                                                        ]
                                                                    },
                                                                    "navigationEndpoint": {
                                                                        "watchEndpoint": {
                                                                            "playlistId": "RDTMAK_super"
                                                                        }
                                                                    },
                                                                }
                                                            },
                                                        ],
                                                    }
                                                }
                                            ]
                                        }
                                    }
                                }
                            }
                        ]
                    }
                }
            }

    client = MockClient()
    mixes = discover_chip_supermixes(client, "Relax", "param_relax")
    # Only Chill Supermix should be returned, Chill Mix 1 filtered out
    assert len(mixes) == 1
    assert mixes[0] == {
        "title": "Chill Supermix",
        "mood_chip": "Relax",
        "playlist_id": "RDTMAK_super",
        "featured_artists": "Artist C, Artist D",
    }


def test_discover_home_core_mixes():
    class MockClient:
        def get_home(self, limit=25):
            return [
                {
                    "title": "Mixed for you",
                    "contents": [
                        {
                            "title": "My Supermix",
                            "playlistId": "RDTMAK_mysuper",
                            "description": "Top picks for you",
                        },
                        {
                            "title": "Random Fleeting Mix",
                            "playlistId": "RDTMAK_random",
                            "description": "Fleeting mix",
                        },
                    ],
                },
                {
                    "title": "Fresh finds, old favorites",
                    "contents": [
                        {
                            "title": "Discover Mix",
                            "playlistId": "RDTMAK_discover",
                            "description": "Weekly discoveries",
                        }
                    ],
                },
            ]

    client = MockClient()
    home_mixes = discover_home_core_mixes(client)
    assert len(home_mixes) == 2
    assert home_mixes[0]["title"] == "My Supermix"
    assert home_mixes[1]["title"] == "Discover Mix"


def test_merge_catalog_tracks():
    existing_rows = [
        {
            "videoId": "vid1",
            "title": "Song One",
            "artists": "Artist One",
            "album": "Album One",
            "duration": "3:00",
            "duration_seconds": "180",
            "first_seen": "2026-09-01T00:00:00Z",
            "last_seen": "2026-09-01T00:00:00Z",
            "times_recommended": "1",
            "latest_position": "10",
            "likeStatus": "INDIFFERENT",
            "inLibrary": "False",
        },
        {
            "videoId": "vid2",
            "title": "Song Two",
            "artists": "Artist Two",
            "album": "Album Two",
            "duration": "2:50",
            "duration_seconds": "170",
            "first_seen": "2026-09-01T00:00:00Z",
            "last_seen": "2026-09-01T00:00:00Z",
            "times_recommended": "1",
            "latest_position": "11",
            "likeStatus": "INDIFFERENT",
            "inLibrary": "False",
        },
    ]
    existing_lookup = {r["videoId"]: r for r in existing_rows}

    new_batch = [
        {
            "videoId": "vid_new",
            "title": "Song New (Brand New)",
            "artists": [{"name": "Artist New", "id": "AN"}],
            "album": {"name": "Album New", "id": "ALN"},
            "duration": "4:00",
            "duration_seconds": 240,
            "likeStatus": "LIKE",
            "inLibrary": True,
        },
        {
            "videoId": "vid2",
            "title": "Song Two",
            "artists": [{"name": "Artist Two", "id": "A2"}],
            "album": {"name": "Album Two", "id": "AL2"},
            "duration": "2:50",
            "duration_seconds": 170,
            "likeStatus": "LIKE",
            "inLibrary": True,
        },
    ]

    timestamp_run2 = "2026-09-12T04:30:00Z"
    merged, new_count, updated_count = merge_catalog_tracks(
        existing_rows, existing_lookup, new_batch, timestamp_run2
    )

    assert len(merged) == 3
    assert new_count == 1
    assert updated_count == 1

    # 1. New song MUST be prepended at the very top (index 0)
    assert merged[0]["videoId"] == "vid_new"
    assert merged[0]["first_seen"] == timestamp_run2
    assert merged[0]["last_seen"] == timestamp_run2
    assert merged[0]["times_recommended"] == "1"
    assert merged[0]["latest_position"] == "1"

    # 2. Existing songs maintain their exact relative index order (vid1 at index 1, vid2 at index 2)
    assert merged[1]["videoId"] == "vid1"
    assert merged[1]["times_recommended"] == "1"  # Not in new batch, unchanged

    assert merged[2]["videoId"] == "vid2"
    assert merged[2]["times_recommended"] == "2"  # In new batch, incremented
    assert merged[2]["last_seen"] == timestamp_run2
    assert merged[2]["latest_position"] == "2"
    assert merged[2]["likeStatus"] == "LIKE"


def test_read_existing_catalog_and_roundtrip():
    with tempfile.TemporaryDirectory() as tmp_dir:
        csv_path = os.path.join(tmp_dir, "test_mix.csv")
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            f.write(
                "videoId,title,artists,album,duration,duration_seconds,first_seen,last_seen,times_recommended,latest_position,likeStatus,inLibrary\n"
            )
            f.write(
                "v123,Track Title,Artist A,Album A,3:30,210,2026-09-01T00:00:00Z,2026-09-08T00:00:00Z,3,5,LIKE,True\n"
            )

        rows, lookup = read_existing_catalog(csv_path)
        assert len(rows) == 1
        assert "v123" in lookup
        assert lookup["v123"]["title"] == "Track Title"
        assert lookup["v123"]["times_recommended"] == "3"
        assert rows[0]["videoId"] == "v123"


def test_fetch_and_merge_mix_destinations(tmp_path, monkeypatch):
    class MockClient:
        def get_playlist(self, playlist_id, limit=400):
            return {
                "title": "Chill Supermix",
                "tracks": [
                    {
                        "videoId": "vid_mix1",
                        "title": "Chill Track",
                        "artists": [{"name": "Chill Artist"}],
                        "album": {"name": "Chill Album"},
                        "duration": "3:00",
                        "duration_seconds": 180,
                    }
                ],
            }

    monkeypatch.setattr("src.mood_mixes.get_thread_client", lambda: MockClient())

    mix_info = {
        "title": "Chill Supermix",
        "playlist_id": "PL_chill",
        "mood_chip": "Relax",
    }
    output_dir = str(tmp_path / "mixes")

    result = fetch_and_merge_mix(mix_info, output_base_dir=output_dir)

    assert result["mix_slug"] == "chill_supermix"
    assert result["total_tracks"] == 1

    csv_path = tmp_path / "mixes" / "chill_supermix.csv"
    yaml_path = tmp_path / "meta" / "mixes" / "chill_supermix.yaml"

    assert csv_path.exists()
    assert yaml_path.exists()
    assert not (tmp_path / "mixes" / "chill_supermix.yaml").exists()


def test_sync_all_mood_mixes_destinations(tmp_path, monkeypatch):
    class MockClient:
        def get_playlist(self, playlist_id, limit=400):
            return {
                "title": "Energy Supermix",
                "tracks": [
                    {
                        "videoId": "vid_energy",
                        "title": "Energy Track",
                        "artists": [{"name": "Energy Artist"}],
                        "album": {"name": "Energy Album"},
                        "duration": "2:30",
                        "duration_seconds": 150,
                    }
                ],
            }

    monkeypatch.setattr("src.mood_mixes.get_thread_client", lambda: MockClient())
    monkeypatch.setattr(
        "src.mood_mixes.discover_all_supermixes",
        lambda _client: [
            {"title": "Energy Supermix", "playlist_id": "PL_energy", "mood_chip": "Workout"}
        ],
    )

    output_dir = str(tmp_path / "mixes")
    results = sync_all_mood_mixes(output_base_dir=output_dir, max_workers=1)

    assert len(results) == 1
    assert results[0]["mix_slug"] == "energy_supermix"

    assert (tmp_path / "mixes" / "energy_supermix.csv").exists()
    assert (tmp_path / "meta" / "mixes" / "energy_supermix.yaml").exists()
    assert not (tmp_path / "mixes" / "energy_supermix.yaml").exists()


def test_assign_unique_mix_slugs_collisions_and_emoji_fallback():
    from src.mood_mixes import _assign_unique_mix_slugs, _resolve_mix_slug

    assert _resolve_mix_slug({"title": "🔥", "playlist_id": "PL_99"}) == "pl_99"
    assert _resolve_mix_slug({"title": "🔥", "playlist_id": "🔥"}) == "mood_mix"

    mixes = [
        {"title": "Chill Supermix", "playlist_id": "PL1", "mood_chip": "Relax"},
        {"title": "Chill Supermix", "playlist_id": "PL2", "mood_chip": "Focus"},
        {"title": "Chill Supermix", "playlist_id": "PL3", "mood_chip": "Focus"},
        {"title": "Chill Supermix", "playlist_id": "PL4", "mood_chip": "Focus"},
    ]
    assigned = [slug for _, slug in _assign_unique_mix_slugs(mixes)]
    assert assigned == [
        "chill_supermix",
        "chill_supermix_focus",
        "chill_supermix_2",
        "chill_supermix_3",
    ]


def test_fetch_and_merge_mix_preserves_first_captured_and_tracks_refresh(tmp_path, monkeypatch):
    from src.changes import ChangeTracker

    class MockClient:
        def get_playlist(self, playlist_id, limit=400):
            return {
                "title": "Energy Supermix",
                "tracks": [
                    {
                        "videoId": "vid_energy",
                        "title": "Energy Track",
                        "artists": [{"name": "Energy Artist"}],
                        "album": {"name": "Energy Album"},
                        "duration": "2:30",
                        "duration_seconds": 150,
                    }
                ],
            }

    monkeypatch.setattr("src.mood_mixes.get_thread_client", lambda: MockClient())
    monkeypatch.setattr(
        "src.mood_mixes.discover_all_supermixes",
        lambda _client: [
            {"title": "Energy Supermix", "playlist_id": "PL_energy", "mood_chip": "Workout"}
        ],
    )

    output_dir = str(tmp_path / "mixes")
    ChangeTracker.reset()
    res1 = sync_all_mood_mixes(
        output_base_dir=output_dir,
        max_workers=1,
        run_time=datetime(2026, 9, 1, 10, 0, 0, tzinfo=UTC),
        run_id="gh-1",
    )
    assert res1[0]["updated_tracks"] == 0
    assert ChangeTracker.get_changes()[0].count == 1

    ChangeTracker.reset()
    res2 = sync_all_mood_mixes(
        output_base_dir=output_dir,
        max_workers=1,
        run_time=datetime(2026, 9, 12, 10, 0, 0, tzinfo=UTC),
        run_id="gh-2",
    )
    assert res2[0]["new_tracks"] == 0
    assert res2[0]["updated_tracks"] == 1
    changes = ChangeTracker.get_changes()
    assert len(changes) == 1
    assert changes[0].count == 0
    assert "Refreshed 1 mix catalog(s)" in changes[0].log_message

    yaml_data = yaml.safe_load((tmp_path / "meta" / "mixes" / "energy_supermix.yaml").read_text())
    assert yaml_data["first_captured"] == "2026-09-01T10:00:00Z"
    assert yaml_data["last_updated"] == "2026-09-12T10:00:00Z"


def test_sync_all_mood_mixes_reuses_shared_home_feed(tmp_path, monkeypatch):
    class MockClient:
        def _send_request(self, *_args, **_kwargs):
            raise AssertionError("Should not re-fetch FEmusic_home when shared payload provided")

        def get_home(self, limit=25):
            raise AssertionError("Should not call get_home when home_sections provided")

        def get_playlist(self, playlist_id, limit=400):
            return {
                "title": "My Supermix",
                "tracks": [
                    {"videoId": "v_shared", "title": "Shared Track", "artists": [{"name": "A"}]}
                ],
            }

    shared_raw = {
        "contents": {
            "singleColumnBrowseResultsRenderer": {
                "tabs": [
                    {
                        "tabRenderer": {
                            "content": {
                                "sectionListRenderer": {
                                    "header": {"chipCloudRenderer": {"chips": []}}
                                }
                            }
                        }
                    }
                ]
            }
        }
    }
    shared_sections = [
        {
            "title": "Mixed for you",
            "contents": [
                {"title": "My Supermix", "playlistId": "VLRD_SHARED", "description": "Mix"}
            ],
        }
    ]

    monkeypatch.setattr("src.mood_mixes.get_thread_client", lambda: MockClient())
    results = sync_all_mood_mixes(
        output_base_dir=str(tmp_path / "mixes_shared"),
        max_workers=1,
        run_time=datetime(2026, 9, 12, 10, 0, 0, tzinfo=UTC),
        run_id="gh-3",
        home_response=shared_raw,
        home_sections=shared_sections,
    )
    assert len(results) == 1
    assert results[0]["mix_slug"] == "my_supermix"
    assert results[0]["title"] == "My Supermix"
