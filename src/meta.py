import os
import threading
from glob import glob
from typing import ClassVar

from .markdown import md_lines, md_table
from .reports.charts import build_readme_charts_markdown
from .util import (
    deep_merge,
    deep_sort_keys,
    make_dict_readonly,
    output_path,
    write_file,
    write_output_file,
    yaml_safe_dump,
)

GITHUB_META_KEYS = [
    "event_name",
    "event_schedule",
    "job",
    "ref_name",
    "run_attempt",
    "repository",
    "run_id",
    "run_number",
    "sha",
    "workflow",
]
GITHUB_META_KEYS = tuple(["github_" + v for v in GITHUB_META_KEYS])
GITHUB_META = {
    k.lower().replace("github_", ""): v
    for k, v in os.environ.items()
    if k.lower() in GITHUB_META_KEYS
}
make_dict_readonly(GITHUB_META)
IS_GITHUB = len(GITHUB_META) > 0


class MetaOutput:
    def __init__(self, file, existing_meta=None):
        if existing_meta is None:
            existing_meta = {}
        self.file = file
        self.file_path = output_path(f"{file}.csv")
        self.meta_dict = self.get_default_meta(existing_meta)

    def get_default_meta(self, existing_meta):
        meta = {}
        deep_merge(meta, existing_meta)
        return meta

    def add_meta(self, label_key, value):
        deep_merge(self.meta_dict, {label_key: value})

    def clean_up_meta(self):
        self.meta_dict = {k: v for k, v in self.meta_dict.items() if len(v) > 0}
        self.meta_dict = deep_sort_keys(self.meta_dict)

    def update_file_meta(self):
        self.add_meta("CSV File", file_sizes(self.file_path))

    def write_files(self):
        self.update_file_meta()
        self.clean_up_meta()
        write_output_file(f"meta/{self.file}", yaml_safe_dump(self.meta_dict))


def _format_human_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes}B"
    size = float(num_bytes)
    for unit in ("K", "M", "G"):
        size /= 1024.0
        if size < 1024.0:
            return f"{size:.1f}{unit}" if size < 10 else f"{round(size)}{unit}"
    size /= 1024.0
    return f"{size:.1f}T" if size < 10 else f"{round(size)}T"


def file_sizes(file):
    size_bytes = os.path.getsize(file)
    lines = 0
    with open(file, "rb") as f:
        while chunk := f.read(65536):
            lines += chunk.count(b"\n")
    return {"lines": lines, "size": _format_human_size(size_bytes)}


def file_list():
    path = output_path()
    csv_files = glob(f"{path}/**/*.csv", recursive=True)
    csv_files.sort()
    return [{"file": f, **(file_sizes(f))} for f in csv_files]


def _build_files_table():
    path = output_path()

    def quote(v):
        return f"`{v}`"

    def to_link(file):
        return f"[{quote(file)} ]({file})"

    def fmt_file(file):
        return to_link(file.replace(f"{path}/", ""))

    data = [{k: fmt_file(v) if k == "file" else v for k, v in d.items()} for d in file_list()]
    data = [{"" if k == "file" else k: v for k, v in d.items()} for d in data]
    return md_table(data)


def write_files_index():
    table = _build_files_table()
    markdown = [
        "# 📁 Output Files",
        "[← Back to README](README.md)",
    ]
    if table:
        markdown.append(table)
    write_output_file("FILES.md", md_lines(markdown))


SITE_URL = "https://jwenerd.github.io/ytm-dl/"


def write_readme():
    write_files_index()

    markdown = ["# 📝  output "]
    if IS_GITHUB:
        href = (
            f"https://github.com/{GITHUB_META['repository']}/actions/runs/{GITHUB_META['run_id']}"
        )
        markdown += [f"## ⚙️ [{GITHUB_META['job']} #{GITHUB_META['run_number']}]({href})"]

    markdown += [
        f"> **🌐 Browse the live Listening Log:** **[jwenerd.github.io/ytm-dl]({SITE_URL})**",
        f"**Quick Links:** [🌐 Live Site]({SITE_URL}) · [📰 Listening Reports](reports/README.md) · [🎨 Taste](TASTE.md) · [Milestones](MILESTONES.md) · [📁 Output Files](FILES.md)",
    ]

    charts_md = build_readme_charts_markdown(output_path())
    if charts_md:
        markdown.append(charts_md)

    write_output_file("README.md", md_lines(markdown))


def write_auth_meta():
    auth_info = MetaStore.get("auth").snapshot().get("info")
    if not auth_info or "captured_at" not in auth_info:
        from .api import get_auth_info

        fresh_info = get_auth_info()
        if auth_info:
            fresh_info.update({k: v for k, v in auth_info.items() if v is not None})
        auth_info = fresh_info

    captured = auth_info.get("captured_at", "Unknown")
    age = auth_info.get("age", "Unknown")
    auth_type = auth_info.get("auth_type", "Unknown")

    lines = [
        "### 🔑 Authentication",
        f"- **Mode**: `{auth_type}`",
    ]
    if "captured_at" in auth_info:
        lines.append(f"- **Session Age**: {age} (Captured: `{captured}`)")
    lines.append("- **Status**: ✅ Active & Valid")
    write_file("tmp/step_output/auth_info.md", "\n".join(lines) + "\n")


def write_api_meta():
    data = list(MetaStore.get("api").snapshot().values())
    md = md_lines("### 🤖 API Info", md_table(data))
    write_file("tmp/step_output/api_info.md", md)


def write_meta(updated=False, run_option=""):
    has_updates_path = "tmp/has_updates"
    if updated:
        write_readme()
        write_file(has_updates_path, "1\n")
    elif os.path.exists(has_updates_path):
        os.remove(has_updates_path)

    from .changes import ChangeTracker

    ChangeTracker.write_commit_message(run_option=run_option)
    msg = ChangeTracker.format_commit_message(run_option=run_option)
    write_file(
        "tmp/step_output/commit_message.md",
        f"### 💬 Output Commit Message\n\n```text\n{msg}```\n\n",
    )

    if updated and IS_GITHUB:
        url = f"https://github.com/{GITHUB_META['repository']}/commit/__OUTPUTCOMMIT__?diff=unified&w=1"
        write_file("tmp/commit_link.md", f"### ± [Output Commit]({url})" + "\n\n")

    write_auth_meta()
    write_api_meta()


class MetaStore:
    _instances_lock: ClassVar[threading.Lock] = threading.Lock()
    instances: ClassVar[dict] = {}

    @classmethod
    def reset(cls) -> None:
        with cls._instances_lock:
            cls.instances.clear()

    @classmethod
    def get(cls, name):
        with cls._instances_lock:
            if name not in cls.instances or cls.instances[name] is None:
                cls.instances[name] = cls(name)
            return cls.instances[name]

    def __init__(self, name):
        self.name = name
        self._lock = threading.Lock()
        self.data = {}

    def add(self, key, value):
        with self._lock:
            self.data[key] = value

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self.data)
