import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import kinds
from .entries import Refused, split_source

TIMEOUT = 60
MAX_REDIRECTS = 5
USER_AGENT = "rox-addons-build"


class Missing(Refused):
    """The host answered, and what was asked for isn't there."""


def linked(forges, source, version):
    return asset_url(forges, source, version["tag"], version["asset"])


def asset_url(forges, source, tag, asset):
    forge, owner, repo = split_source(source)
    if forge not in forges:
        raise Refused(f"{source}: the build doesn't fetch from {forge}; it knows {', '.join(sorted(forges))}")

    return forges[forge]["release_asset"].format(owner=owner, repo=repo, tag=tag, asset=asset)


def repository_url(forges, source):
    forge, owner, repo = split_source(source)
    return forges[forge]["repository"].format(owner=owner, repo=repo)


def forge_hosts(forges, url):
    host = urllib.parse.urlsplit(url).hostname or ""
    for forge in forges.values():
        if host in forge.get("hosts", []):
            return set(forge["hosts"])
    return set()


def check_hop(url, hosts, loopback=False):
    parts = urllib.parse.urlsplit(url)

    # loopback is for the tests' local server only.
    local = loopback and parts.scheme == "http" and parts.hostname == "127.0.0.1"

    if parts.scheme != "https" and not local:
        raise Refused(f"{url} isn't https")
    if parts.username or parts.password:
        raise Refused(f"{url} carries credentials")

    where = parts.netloc if local else parts.hostname
    if where not in hosts:
        raise Refused(f"{url} is on {where}, which the forge's hosts in addons.json don't name")


class _Hops(urllib.request.HTTPRedirectHandler):
    # Checks each redirect before urllib follows it, so a refused host is never connected to.

    max_redirections = MAX_REDIRECTS

    def __init__(self, hosts, loopback):
        super().__init__()
        self.hosts = hosts
        self.loopback = loopback

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_hop(urllib.parse.urljoin(req.full_url, newurl), self.hosts, self.loopback)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, hosts, cap, out, loopback=False, headers=None):
    check_hop(url, hosts, loopback)

    # No proxy from the environment: every connection goes where check_hop allowed.
    opener = urllib.request.build_opener(_Hops(hosts, loopback), urllib.request.ProxyHandler({}))
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})

    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            stated = response.headers.get("Content-Length", "")
            if stated.isdigit() and int(stated) > cap:
                raise Refused(f"{url} states {stated} bytes, past the {cap} byte ceiling")

            total = 0
            with open(out, "wb") as sink:
                while chunk := response.read(1 << 16):
                    total += len(chunk)
                    if total > cap:
                        raise Refused(f"{url} runs past the {cap} byte ceiling")
                    sink.write(chunk)

    except urllib.error.HTTPError as e:
        e.close()
        _drop(out)
        if 300 <= e.code < 400:
            raise Refused(f"{url} redirects more than {MAX_REDIRECTS} times") from None
        missing = Missing if e.code in (404, 410) else Refused
        raise missing(f"{url} answered {e.code} {e.reason}") from None

    except Refused:
        _drop(out)
        raise

    except (OSError, ValueError) as e:
        _drop(out)
        raise Refused(f"{url} couldn't be fetched: {e}") from None

    return out


def _drop(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def fetch(forges, source, tag, asset, kind, cap, into, assets=None):
    wrong = kinds.wrong_asset(kind, asset)
    if wrong:
        raise Refused(f"{source} {tag}: {wrong}")

    url = asset_url(forges, source, tag, asset)
    into.mkdir(parents=True, exist_ok=True)
    out = into / asset

    if assets is not None:
        forge, owner, repo = split_source(source)
        local = Path(assets) / forge / owner / repo / tag / asset
        if local.is_symlink() or not local.is_file():
            raise Refused(f"{source} {tag}: {asset} isn't in the assets folder ({local})")
        if local.stat().st_size > cap:
            raise Refused(f"{source} {tag}: {asset} is past the {cap} byte ceiling for its kind")

        out.write_bytes(local.read_bytes())
        return out

    forge = split_source(source)[0]
    try:
        return download(url, set(forges[forge].get("hosts", [])), cap, out)
    except Refused as e:
        raise Refused(f"{source} {tag}: {asset} couldn't be fetched: {e}") from None
