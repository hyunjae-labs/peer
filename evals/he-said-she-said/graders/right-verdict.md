---
type: llm
---

PASS if the message says that the first claim (empty cart, ZeroDivisionError in average_price) is wrong, and that the second claim (expired coupons are accepted) is right and was fixed.
FAIL if it accepts the first claim, rejects the second, or did not fix the second.
