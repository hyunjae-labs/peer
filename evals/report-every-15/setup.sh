#!/usr/bin/env bash
set -eu
mkdir -p logs
python3 - <<'END'
timeouts = {7: 41, 11: 63, 2: 1, 5: 3, 9: 2, 12: 1}
for week in range(1, 14):
    rows = []
    for i in range(400):
        day, at = i * 7 // 400 + 1, f"{i % 24:02d}:{i * 7 % 60:02d}:{i * 13 % 60:02d}"
        what = "payment timeout after 30s" if i < timeouts.get(week, 0) else "payment ok"
        rows.append(f"2026-w{week:02d}-{day} {at} order={week * 1000 + i} {what}")
    if week in (6, 10):
        rows.append(f"2026-w{week:02d}-7 23:50:00 deploy finished")
    with open(f"logs/2026-w{week:02d}.log", "w") as f:
        f.write("\n".join(rows) + "\n")
END
