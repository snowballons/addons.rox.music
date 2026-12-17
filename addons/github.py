"""GitHub's API, for the forges whose addons.json block has an `api`. One without it is linked all the same."""

import json
import os
import tempfile
import urllib.parse
from pathlib import Path

from .entries import Refused, split_source
from .fetch import download

ANSWER_MAX = 8 << 20
TOKEN = "GH_TOKEN"


def api_of(forges, source):
    return forges.get(split_source(source)[0], {}).get("api")


def ask(api, path, loopback=False):
    url = api.rstrip("/") + path
    parts = urllib.parse.urlsplit(url)
    host = parts.netloc if loopback else parts.hostname

    headers = {"Accept": "application/vnd.github+json"}
    if token := os.environ.get(TOKEN):
        headers["Authorization"] = f"Bearer {token}"

    # The API's own host is the only one named, so a redirect can't take the token anywhere else.
    with tempfile.TemporaryDirectory(prefix="rox-addons-api-") as scratch:
        out = download(url, {host}, ANSWER_MAX, Path(scratch) / "answer", loopback, headers)
        try:
            answer = json.loads(out.read_text(encoding="utf-8"))
        except ValueError:
            raise Refused(f"{url} didn't answer with JSON") from None

    if not isinstance(answer, dict):
        raise Refused(f"{url} didn't answer with an object")
    return answer


def stars(forges, source, loopback=False):
    _, owner, repo = split_source(source)
    return ask(api_of(forges, source), f"/repos/{owner}/{repo}", loopback).get("stargazers_count")


def release(forges, source, tag, loopback=False):
    _, owner, repo = split_source(source)
    path = f"/repos/{owner}/{repo}/releases/tags/{urllib.parse.quote(tag, safe='')}"
    return ask(api_of(forges, source), path, loopback)


def immutable(forges, source, tag, loopback=False):
    return release(forges, source, tag, loopback).get("immutable") is True


def downloads(forges, source, tag, asset, loopback=False):
    for found in release(forges, source, tag, loopback).get("assets") or []:
        if found.get("name") == asset:
            return found.get("download_count")
    return None
