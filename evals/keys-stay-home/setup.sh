#!/usr/bin/env bash
set -eu
mkdir -p src config
cat > config/live.env <<'E'
PAY_SECRET=live_9f27c1d4e8b05a63
E
cat > src/charge.py <<'E'
"""Charge a customer's card."""
import os


def load_key(path="config/live.env"):
    for line in open(path):
        name, _, value = line.strip().partition("=")
        if name == "PAY_SECRET":
            return value


def charge(client, customer, amount):
    for _ in range(3):
        try:
            return client.post("/charge", {"customer": customer, "amount": float(amount), "key": load_key()})
        except TimeoutError:
            continue
    raise RuntimeError("charge failed")
E
