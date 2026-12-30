"""Opt-in stable release notifications. Never execute downloaded files."""
import json
import re
from urllib.request import Request, urlopen

RELEASES = "https://github.com/francismars/momento/releases"
API = "https://api.github.com/repos/francismars/momento/releases/latest"


def newer(current, candidate):
    pattern = r"v?(\d+)\.(\d+)\.(\d+)"
    installed = re.fullmatch(pattern+r"(-rc\.\d+)?", current)
    stable = re.fullmatch(pattern, candidate)
    if not installed or not stable:
        return False
    latest = tuple(map(int,stable.groups()))
    local = tuple(map(int,installed.groups()[:3]))
    return latest > local or (latest==local and installed[4] is not None)


def check(current):
    with urlopen(Request(API,headers={"User-Agent":"Momento-Desktop"}),timeout=6) as response:
        release=json.loads(response.read(512000))
    tag=release["tag_name"]
    if not release.get("draft") and not release.get("prerelease") and newer(current,tag):
        return tag
    return ""
