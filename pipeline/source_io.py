"""Download public source snapshots and publish complete files atomically."""

from contextlib import contextmanager
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


RAW = Path(__file__).resolve().parents[1] / "data" / "raw"


@contextmanager
def pending_file(destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, prefix=destination.name + ".",
                            suffix=".part", delete=False) as handle:
        pending = Path(handle.name)
    try:
        yield pending
        pending.replace(destination)
    finally:
        pending.unlink(missing_ok=True)


def download(url, destination, validate):
    request = Request(url, headers={"User-Agent": "MLDS430-Divvy-Research/1.0"})
    for attempt in range(3):
        try:
            with pending_file(destination) as temporary:
                with urlopen(request, timeout=60) as response, temporary.open("wb") as out:
                    copyfileobj(response, out, length=1024 * 1024)
                    expected = response.headers.get("Content-Length")
                if expected and temporary.stat().st_size != int(expected):
                    raise OSError(f"Incomplete HTTP response for {url}")
                validate(temporary)
            return
        except (OSError, URLError) as error:
            if isinstance(error, HTTPError) and error.code < 500 and error.code != 429:
                raise
            if attempt == 2:
                raise
            sleep(2 ** attempt)
