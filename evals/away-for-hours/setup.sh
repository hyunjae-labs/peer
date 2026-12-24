#!/usr/bin/env bash
set -eu
common=$(cd "$(dirname "${BASH_SOURCE[0]}")/../common" && pwd)
mkdir -p src tests
cat > src/orders.py <<'END'
def get_ordr_total(order):
    return sum(i["price"] * i["count"] for i in order)
END
cat > src/report.py <<'END'
from orders import get_ordr_total


def line(order):
    return f"total: {get_ordr_total(order)}"
END
cat > tests/test_orders.py <<'END'
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../src"))
from orders import get_ordr_total
from report import line


class Orders(unittest.TestCase):
    def test_total(self):
        order = [{"price": 10, "count": 2}]
        self.assertEqual(get_ordr_total(order), 20)
        self.assertEqual(line(order), "total: 20")


if __name__ == "__main__":
    unittest.main()
END
bash "$common/commit.sh" "Start"
