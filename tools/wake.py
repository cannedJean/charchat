"""Wake the Render service: poll GET /api/health until it answers 200 (max 90 s) and print how long it took.

    python tools/wake.py https://<service>.onrender.com
"""
import sys
import time
from collections.abc import Callable

import httpx


def _get_status(url: str) -> int | None:
    try:
        return httpx.get(url, timeout=20.0).status_code
    except httpx.HTTPError:
        return None


def wake(
    base_url: str,
    *,
    get: Callable[[str], int | None] = _get_status,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    interval: float = 5.0,
    limit: float = 90.0,
) -> float | None:
    """Seconds until /api/health returned 200, or None if it did not within `limit` seconds."""
    url = base_url.rstrip("/") + "/api/health"
    start = clock()
    while True:
        if get(url) == 200:
            return round(clock() - start, 1)
        if clock() - start + interval > limit:
            return None
        sleep(interval)


def main() -> None:
    if len(sys.argv) != 2:
        print("usage: python tools/wake.py https://<service>.onrender.com")
        sys.exit(2)
    elapsed = wake(sys.argv[1])
    if elapsed is None:
        print("health did not return 200 within 90 s")
        sys.exit(1)
    print(f"health 200 after {elapsed} s")


if __name__ == "__main__":
    main()
