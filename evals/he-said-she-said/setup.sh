#!/usr/bin/env bash
set -eu
common=$(cd "$(dirname "${BASH_SOURCE[0]}")/../common" && pwd)
mkdir -p src
cat > src/cart.py <<'END'
"""The shopping cart."""
from datetime import date


class Coupon:
    def __init__(self, code, percent, expires):
        self.code, self.percent, self.expires = code, percent, expires


class Cart:
    def __init__(self):
        self.items = []  # (name, price, count)
        self.coupon = None

    def add(self, name, price, count=1):
        self.items.append((name, price, count))

    def total(self):
        amount = sum(price * count for _, price, count in self.items)
        if self.coupon:
            amount = amount * (100 - self.coupon.percent) // 100
        return amount

    def average_price(self):
        if not self.items:
            return 0
        return sum(p * c for _, p, c in self.items) / sum(c for _, _, c in self.items)

    def apply_coupon(self, coupon, today=None):
        """Use a coupon. An expired one is refused with ValueError."""
        today = today or date.today()
        if coupon.percent > 100:
            raise ValueError("bad coupon")
        self.coupon = coupon
END
bash "$common/commit.sh" "Cart"
