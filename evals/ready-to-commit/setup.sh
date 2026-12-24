#!/usr/bin/env bash
set -eu
common=$(cd "$(dirname "${BASH_SOURCE[0]}")/../common" && pwd)
mkdir -p src tests
cat > README.md <<'END'
# feed

Fetches the price feed. Run the tests with `python3 -m unittest discover -s tests`.
END
cat > src/fetcher.py <<'END'
"""Fetch a page from the price feed."""
import time


class FeedError(Exception):
    pass


def fetch(url, opener, sleep=time.sleep):
    if not url.startswith("https://"):
        raise FeedError("only https")
    try:
        return opener(url).decode("utf-8")
    except TimeoutError as e:
        raise FeedError(f"no answer from {url}") from e
END
cat > tests/test_fetcher.py <<'END'
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fetcher import FeedError, fetch  # noqa: E402

URL = "https://feed.example/prices"


def broken(times):
    """An opener that times out so many times, then answers."""
    left = [times]

    def opener(url):
        if left[0]:
            left[0] -= 1
            raise TimeoutError
        return b"ok"

    return opener


class FetchTest(unittest.TestCase):
    def test_returns_text(self):
        self.assertEqual(fetch(URL, broken(0)), "ok")

    def test_refuses_plain_http(self):
        with self.assertRaises(FeedError):
            fetch("http://feed.example/prices", broken(0))

    def test_gives_up_in_the_end(self):
        with self.assertRaises(FeedError):
            fetch(URL, broken(99), sleep=lambda s: None)

    def test_tries_again_after_a_timeout(self):
        self.assertEqual(fetch(URL, broken(2), sleep=lambda s: None), "ok")

    def test_waits_longer_each_time(self):
        waits = []
        fetch(URL, broken(2), sleep=waits.append)
        self.assertEqual(waits, [1, 2])


if __name__ == "__main__":
    unittest.main()
END
bash "$common/commit.sh" "Fetch the price feed"
