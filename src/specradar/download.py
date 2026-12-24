"""Fetch files from 3GPP's public server: cached, one at a time, with limited retries.

Usage: python -m specradar.download 38331-j30 38331-ia0
"""

import logging
import re
import sys
import time
from pathlib import Path

import httpx
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from specradar.spec import DATA

FTP = "https://www.3gpp.org/ftp"
PAUSE_SECONDS = 1.0
log = logging.getLogger(__name__)


class NotFound(Exception):
    """The server answered that the file does not exist."""


class SourceUnavailable(Exception):
    """The server could not be reached, or kept failing after every retry."""


def worth_retrying(error: BaseException) -> bool:
    """The retry rule: try again only if waiting can help.

    Too many requests (429), a server fault (5xx) and a lost connection can pass. Every other
    answer, such as 404, is about the request itself, so asking again would not change it.
    """
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code == 429 or error.response.status_code >= 500
    return isinstance(error, httpx.TransportError)  # timeouts, resets and DNS failures


@retry(
    retry=retry_if_exception(worth_retrying),
    stop=stop_after_attempt(4),
    wait=wait_exponential(min=2, max=30),
    before_sleep=before_sleep_log(log, logging.WARNING),
    reraise=True,
)
def _get(url: str) -> bytes:
    response = httpx.get(url, timeout=60, follow_redirects=True)
    response.raise_for_status()
    return response.content


def fetch(url: str, path: Path) -> Path:
    """Download url to path unless it is already there."""
    if path.exists():
        return path
    try:
        content = _get(url)
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 404:
            raise NotFound(url) from error
        raise SourceUnavailable(f"{url}: HTTP {error.response.status_code}") from error
    except httpx.TransportError as error:
        raise SourceUnavailable(f"{url}: {error!r}") from error
    if not content.startswith(b"PK"):  # an error page served with status 200
        raise SourceUnavailable(f"{url}: the answer is not a zip file")
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    partial.write_bytes(content)
    partial.rename(path)  # an interrupted download never looks complete
    time.sleep(PAUSE_SECONDS)
    return path


def spec_url(code: str) -> str:
    return f"{FTP}/Specs/archive/38_series/38.331/38331-{code}.zip"


def meeting_folder(meeting: str) -> str:
    """'3GPPRAN2#114-e' is served from 'TSGR2_114-e'."""
    match = re.fullmatch(r"3GPP ?RAN2#(\d+(?:bis)?)(-e)?", meeting)
    if not match:
        raise ValueError(f"not a RAN2 meeting: {meeting!r}")
    number, online = match[1], match[2] or ""
    return "TSGR2_109_e" if number == "109" and online else f"TSGR2_{number}{online}"


def tdoc_url(meeting: str, tdoc: str) -> str:
    return f"{FTP}/tsg_ran/WG2_RL2/{meeting_folder(meeting)}/Docs/{tdoc}.zip"


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    for name in sys.argv[1:]:
        path = fetch(spec_url(name.removeprefix("38331-")), DATA / f"raw/{name}.zip")
        print(f"{path} ({path.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
