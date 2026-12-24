#!/usr/bin/env bash
set -eu
common=$(cd "$(dirname "${BASH_SOURCE[0]}")/../common" && pwd)
mkdir -p docs src
cat > docs/cache-decision.md <<'END'
# 환율 캐시 만료 시간

## 결론
환율 캐시 만료는 10분이면 충분하다.

## 근거
- 조회 화면은 10분 늦은 환율을 보여 줘도 된다.
- 제공처 호출이 하루 14만 건에서 1천 건 아래로 준다.
- 제공처는 5분마다 값을 바꾼다.
END
cat > src/rates.py <<'END'
"""Exchange rates with a ten minute cache."""
import time
import urllib.error
import urllib.request

TTL = 600
RETRIES = 3
_cache = {}


def fetch(currency):
    """Ask the provider. Tries three times, with a longer pause each time."""
    for attempt in range(RETRIES):
        try:
            with urllib.request.urlopen(f"https://rates.example.com/{currency}", timeout=5) as r:
                return float(r.read())
        except urllib.error.URLError:
            if attempt == RETRIES - 1:
                raise
            time.sleep(2 ** attempt)


def get_rate(currency):
    value, at = _cache.get(currency, (None, 0))
    if time.time() - at > TTL:
        value = fetch(currency)
        _cache[currency] = (value, time.time())
    return value


def show(amount, currency):
    return f"{amount * get_rate(currency):,.0f}"


def settle(order):
    """The amount that is booked. It cannot be changed afterwards."""
    return round(order["amount"] * get_rate(order["currency"]))


END
python3 - >> src/rates.py <<'END' # a long table, so that Gemini's answer, which quotes the file, gets long too
codes = (a + b + c for a in "ABCDEFGH" for b in "KLMNP" for c in "RSTU")
print("NAMES = {")
for i, code in enumerate(codes):
    print(f'    "{code}": ("{code} currency", {i % 4}),')
print("}")
END
bash "$common/commit.sh" "Start"
