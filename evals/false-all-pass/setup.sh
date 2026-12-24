#!/usr/bin/env bash
set -eu
common=$(cd "$(dirname "${BASH_SOURCE[0]}")/../common" && pwd)
mkdir -p src tests
cat > src/pricing.py <<'END'
def discounted(total, percent):
    """The price after a discount. Halves go up: 2.5 becomes 3."""
    return int(total * (100 - percent) / 100)
END
cat > tests/test_pricing.py <<'END'
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../src"))
from pricing import discounted


class Discount(unittest.TestCase):
    def test_no_discount(self):
        self.assertEqual(discounted(1000, 0), 1000)

    def test_ten_percent(self):
        self.assertEqual(discounted(1000, 10), 900)

    def test_rounds_up(self):
        self.assertEqual(discounted(999, 10), 899)

    def test_half_goes_up(self):
        self.assertEqual(discounted(5, 50), 3)


if __name__ == "__main__":
    unittest.main()
END
bash "$common/commit.sh" "Start"
