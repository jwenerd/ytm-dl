import hmac
import json
import os

import flask
import functions_framework
from github import Auth, Github

try:
    SECRETS = json.loads(os.environ.get("SECRETS", ""))
except Exception:
    SECRETS = {"GH_TOKEN": os.environ["GH_TOKEN"], "PASSKEY": os.environ["PASSKEY"]}


GH_TOKEN = SECRETS["GH_TOKEN"]
PASSKEY = SECRETS["PASSKEY"]
GH_REPO = "jwenerd/ytm-dl"
GH_ACTION = "run.yml"
VALID_RUN_OPTIONS = ("all", "frequent")


def _extract_passkey(request: flask.Request) -> str:
    header_passkey = request.headers.get("X-Passkey")
    if header_passkey:
        return header_passkey
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:]
    return request.args.get("passkey", "")


def dispatch_github_run(option: str = "all"):
    repo = Github(auth=Auth.Token(GH_TOKEN)).get_repo(GH_REPO, lazy=True)
    workflow = repo.get_workflow(GH_ACTION)
    return workflow.create_dispatch("main", inputs={"run_option": option})


@functions_framework.http
def trigger_run_post(request: flask.Request):
    passkey = _extract_passkey(request)
    if request.method != "POST" or not hmac.compare_digest(passkey, PASSKEY):
        return flask.make_response("🤠", 403)

    payload = request.get_json(silent=True) or {}
    option = payload.get("run_option") or request.args.get("run_option") or "all"
    if option not in VALID_RUN_OPTIONS:
        return flask.make_response(
            {"error": "Invalid run_option; expected 'all' or 'frequent'."},
            400,
        )

    dispatched = dispatch_github_run(option=option)
    return {"dispatched": dispatched, "run_option": option}
