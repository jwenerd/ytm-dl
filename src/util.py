import hashlib
import os
import re
from datetime import UTC, date, datetime, timedelta
from types import MappingProxyType
from zoneinfo import ZoneInfo

import yaml

YAML_SAFE_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
YAML_SAFE_DUMPER = getattr(yaml, "CSafeDumper", yaml.SafeDumper)


def yaml_safe_load(stream):
    """Loads YAML using libyaml CSafeLoader when available, falling back to SafeLoader."""
    return yaml.load(stream, Loader=YAML_SAFE_LOADER)


def yaml_safe_dump(data, stream=None, **kwargs):
    """Dumps YAML using libyaml CSafeDumper when available, falling back to SafeDumper."""
    return yaml.dump(data, stream=stream, Dumper=YAML_SAFE_DUMPER, **kwargs)


def get_user_timezone() -> ZoneInfo:
    """Returns the user configured timezone (default 'America/Denver')."""
    tz_name = os.environ.get("YTM_TIMEZONE", "America/Denver")
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo("America/Denver")


def get_effective_listening_date(
    dt: datetime | None = None, cutoff_hour: int = 4, tz: ZoneInfo | None = None
) -> date:
    """
    Returns the effective listening date for a given datetime.
    Hours prior to cutoff_hour (default 4:00 AM) are considered the late-night
    continuation of the previous calendar day's listening session.
    """
    if dt is None:
        dt = datetime.now(UTC)
    elif dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)

    target_tz = tz or get_user_timezone()
    local_dt = dt.astimezone(target_tz)

    if local_dt.hour < cutoff_hour:
        return local_dt.date() - timedelta(days=1)
    return local_dt.date()


def slugify(text: str) -> str:
    """Converts display names to clean snake_case filenames."""
    text = text.strip().lower()
    text = text.replace("'", "").replace("’", "")
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")


# todo output file class


def create_directory(path):
    if path and not os.path.exists(path):
        os.makedirs(path, exist_ok=True)


def output_path(file=""):
    if len(file) > 0:
        file = f"/{file}"
    return f"output{file}"


def resolve_meta_dir(output_dir: str) -> str:
    """
    Resolves companion metadata directory preserving folder hierarchy under 'meta/'.
    e.g. 'output/mixes' -> 'output/meta/mixes'
         'output/home'  -> 'output/meta/home'
         '/tmp/x/home'  -> '/tmp/x/meta/home'
    """
    parent = os.path.dirname(output_dir)
    folder = os.path.basename(output_dir.rstrip("/\\"))
    return os.path.join(parent, "meta", folder) if parent else os.path.join("meta", folder)


def file_exists(file):
    return os.path.isfile(file)


def file_hash(file):
    file = output_path(file)
    if not file_exists(file):
        return ""

    with open(file, "rb") as f:
        data = f.read()
    return hashlib.sha256(data).hexdigest()


def write_file(file, content):
    create_directory(os.path.dirname(file))
    tmp_path = f"{file}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(str(content))
    os.replace(tmp_path, file)


def write_output_yaml(file, records):
    write_output_file(f"{file}", yaml_safe_dump(records))


def read_output_yaml(file):
    try:
        with open(output_path(file), encoding="utf-8") as f:
            return yaml_safe_load(f)
    except OSError:
        return None


def write_output_file(file, content):
    write_file(output_path(file), content)


def deep_merge(dict1, dict2):
    for key, value in dict2.items():
        if isinstance(value, dict) and key in dict1:
            deep_merge(dict1[key], value)
        else:
            dict1[key] = value


def make_dict_readonly(d):
    for k, v in d.items():
        if isinstance(v, dict):
            make_dict_readonly(v)
            d[k] = MappingProxyType(v)


def deep_sort_keys(d):
    if isinstance(d, dict):
        sorted_keys = sorted(d.keys())
        return {key: deep_sort_keys(d[key]) for key in sorted_keys}
    return d
