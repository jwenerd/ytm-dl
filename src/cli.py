import concurrent.futures
import os
import string
import sys

from src.api import (
    ApiMethod,
    AuthenticationExpiredError,
    get_thread_client,
    report_auth_failure,
    suggest_search,
    validate_auth,
)
from src.changes import ChangeTracker
from src.home_catalog import fetch_home_browse, fetch_rich_home_sections, sync_all_home_shelves
from src.meta import MetaStore, write_meta
from src.mood_mixes import sync_all_mood_mixes
from src.output import Output, update_search_suggestions


def _load_shared_home_feed() -> tuple[dict, list[dict]]:
    """Fetches `FEmusic_home` once for sharing across mood mix and home shelf syncs."""
    client = get_thread_client()
    home_response = fetch_home_browse(client)
    home_sections = fetch_rich_home_sections(client, limit=50, home_response=home_response)
    return home_response, home_sections


def ytmusic_to_file(file: str):
    records, meta = ApiMethod(f"get_{file}").perform()
    return Output(file, records, meta).write_files()


def do_search_suggestions():
    with concurrent.futures.ThreadPoolExecutor() as executor:
        search_results = list(executor.map(suggest_search, list(string.ascii_lowercase)))
    search_results = {row[0]: row[1] for row in search_results}
    return update_search_suggestions(search_results)


def do_updates(option: str, extra_args: list[str] | None = None) -> None:
    if extra_args is None:
        extra_args = sys.argv[2:]

    ChangeTracker.reset()
    MetaStore.reset()
    if option not in [
        "all",
        "frequent",
        "mixes",
        "home",
        "auth",
        "report",
        "mail",
        "enrich",
        "milestones",
        "taste",
        "site",
    ]:
        print(
            "Option must be all, frequent, mixes, home, auth, report, mail, enrich, milestones, taste, or site"
        )
        print("  given: " + str(option))
        sys.exit(1)

    if option == "site":
        from src.site.builder import run_site_cli

        run_site_cli(extra_args)
        return

    if option == "taste":
        from src.reports.taste import run_taste_cli

        run_taste_cli(extra_args)
        return

    if option == "milestones":
        from src.reports.milestones import run_milestones_cli

        run_milestones_cli(extra_args)
        return

    if option == "enrich":
        from src.reports.artist_tags import run_enrich_cli

        run_enrich_cli(extra_args)
        return

    if option == "mail":
        from src.reports.mailer import run_mail_cli

        run_mail_cli(extra_args)
        return

    if option == "report":
        from src.reports.rotator import run_reports

        cadence = extra_args[0] if len(extra_args) >= 1 else None
        generated = run_reports(output_dir="output", force_cadence=cadence)
        if generated:
            print(f"✓ Generated AI listening report(s): {', '.join(generated)}")
        else:
            print("ℹ No reports due for generation.")
        return

    try:
        auth_info = validate_auth()
    except AuthenticationExpiredError as e:
        report_auth_failure(e)
        sys.exit(1)

    if option == "auth":
        captured = auth_info.get("captured_at", "Unknown")
        age = auth_info.get("age", "Unknown")
        auth_type = auth_info.get("auth_type", "browser.json")
        sample = auth_info.get("sample_count", 0)
        print("✓ YouTube Music authentication is valid!")
        print(f"  Auth Mode:        {auth_type}")
        if "captured_at" in auth_info:
            print(f"  Session Captured: {captured} ({age})")
        print(f"  Probe Result:     Successfully verified {sample} liked track sample.")
        from src.meta import write_auth_meta

        write_auth_meta()
        return

    if option == "mixes":
        sync_all_mood_mixes()
        ApiMethod.save_api_artifact()
        write_meta(len(ChangeTracker.get_changes()) > 0, run_option=option)
        return

    if option == "home":
        sync_all_home_shelves()
        ApiMethod.save_api_artifact()
        write_meta(len(ChangeTracker.get_changes()) > 0, run_option=option)
        return

    files = ["liked_songs", "library_songs", "history"]
    if option == "all":
        files += ["library_subscriptions", "library_artists", "library_albums"]
        files += ["library_upload_songs", "library_upload_artists", "library_upload_albums"]

    files_written = []
    with concurrent.futures.ThreadPoolExecutor() as executor:
        files_written += list(executor.map(ytmusic_to_file, files))

    from src.reports.context import PostSyncContext

    shared_ctx = PostSyncContext(output_dir="output")

    if option == "all":
        search_res = do_search_suggestions()
        if search_res:
            files_written.append(search_res)
        home_response, home_sections = _load_shared_home_feed()
        sync_all_mood_mixes(home_response=home_response, home_sections=home_sections)
        sync_all_home_shelves(shelves=home_sections)
        try:
            from src.reports.artist_tags import enrich_artist_tags

            tag_res = enrich_artist_tags(output_dir="output", shared_context=shared_ctx)
            if tag_res["tagged"] > 0:
                ChangeTracker.record(
                    emoji="🏷️",
                    label="Artist Tags",
                    count=tag_res["tagged"],
                    log_message=f"✨ Tagged {tag_res['tagged']} new artists",
                )
        except Exception as e:
            print(f"Warning: Failed to enrich artist tags: {e}")
        try:
            from src.reports.taste import sync_taste

            taste_res = sync_taste(output_dir="output", shared_context=shared_ctx)
            if taste_res["updated"]:
                ChangeTracker.record(
                    emoji="🎨",
                    label="Taste Profile",
                    count=1,
                    log_message="✨ Updated taste profile (TASTE.md)",
                )
        except Exception as e:
            print(f"Warning: Failed to sync taste profile: {e}")

    files_written = set(filter(None, files_written))
    history_updated = any("history" in str(f) for f in files_written)
    likes_updated = any("liked_songs" in str(f) for f in files_written)

    # Sync recommendation discovery ledger & badges before milestones/reports
    discovery_changed = False
    if history_updated or likes_updated or not os.path.isfile("output/meta/discovery.yaml"):
        try:
            from src.reports.discovery import sync_discovery

            disc_res = sync_discovery(output_dir="output", shared_context=shared_ctx)
            discovery_changed = bool(disc_res.get("changed"))
            if disc_res["new_hits"] > 0 or disc_res["new_badges"] > 0:
                ChangeTracker.record(
                    emoji="🎯",
                    label="Discovery Hits",
                    count=disc_res["new_hits"] + disc_res["new_badges"],
                    log_message=(
                        f"✨ Logged {disc_res['new_hits']} discovery hit(s) "
                        f"and {disc_res['new_badges']} badge unlock(s)"
                    ),
                )
        except Exception as e:
            print(f"Warning: Failed to sync discovery: {e}")

    # Sync deterministic milestones & obsessions when history/likes/discovery changed or output is missing
    if (
        history_updated
        or likes_updated
        or discovery_changed
        or not os.path.isfile("output/MILESTONES.md")
    ):
        try:
            from src.reports.milestones import sync_milestones

            ms_res = sync_milestones(output_dir="output", shared_context=shared_ctx)
            if ms_res["newly_unlocked"] > 0:
                ChangeTracker.record(
                    emoji="🏆",
                    label="Milestones",
                    count=ms_res["newly_unlocked"],
                    log_message=(
                        f"✨ Unlocked {ms_res['newly_unlocked']} new listening milestone(s)"
                    ),
                )
        except Exception as e:
            print(f"Warning: Failed to sync milestones: {e}")

    # Evaluate lazy-man AI reports after sync
    try:
        from src.reports.rotator import run_reports

        reports_generated = run_reports(
            output_dir="output",
            refresh_nocturnal=history_updated,
            shared_context=shared_ctx,
        )
        if reports_generated:
            print(f"✓ Generated listening report(s): {', '.join(reports_generated)}")
            try:
                from src.util import write_file

                write_file("tmp/reports_generated.txt", "\n".join(reports_generated) + "\n")
            except Exception:
                pass
            ChangeTracker.record(
                emoji="📰",
                label="Listening Reports",
                count=len(reports_generated),
                log_message=f"✨ {', '.join(r.capitalize() for r in reports_generated)} report{'s' if len(reports_generated) > 1 else ''} generated",
            )
            if "daily" in reports_generated:
                try:
                    from src.reports.milestones import sync_milestones

                    sync_milestones(output_dir="output", shared_context=shared_ctx)
                except Exception as e:
                    print(f"Warning: Failed to refresh milestones after daily report: {e}")
    except Exception as e:
        print(f"Warning: Failed to evaluate listening reports: {e}")

    output_updates = len(files_written) > 0 or len(ChangeTracker.get_changes()) > 0

    ApiMethod.save_api_artifact()
    write_meta(output_updates, run_option=option)


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    option = args[0] if len(args) >= 1 else ""
    do_updates(option, extra_args=args[1:])
