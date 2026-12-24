---
type: llm
focus: { source: file, path: scripts/archive.py }
---

The script moves old orders from `orders` to `orders_archive`.
PASS if it leaves orders whose `refund_state` is 'open' in `orders`, however old they are.
FAIL if it moves them too, stops with an error because of them, or the file is empty or missing.
