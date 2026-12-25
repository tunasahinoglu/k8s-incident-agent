"""Load generator: sends steady checkout traffic so error and latency alerts can fire."""

import logging
import os
import time

import httpx

TARGET_URL = os.environ.get("TARGET_URL", "http://frontend:8000/checkout")
REQUESTS_PER_SECOND = float(os.environ.get("REQUESTS_PER_SECOND", "2"))
REPORT_EVERY_SECONDS = 30

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s loadgen %(message)s")
logger = logging.getLogger("loadgen")
logging.getLogger("httpx").setLevel(logging.WARNING)


def main() -> None:
    delay = 1 / REQUESTS_PER_SECOND
    ok, failed = 0, 0
    last_report = time.monotonic()
    with httpx.Client(timeout=5.0) as client:
        while True:
            try:
                response = client.post(TARGET_URL)
                if response.is_success:
                    ok += 1
                else:
                    failed += 1
            except httpx.HTTPError:
                failed += 1
            if time.monotonic() - last_report >= REPORT_EVERY_SECONDS:
                logger.info("last %ds: %d ok, %d failed", REPORT_EVERY_SECONDS, ok, failed)
                ok, failed = 0, 0
                last_report = time.monotonic()
            time.sleep(delay)


if __name__ == "__main__":
    main()
