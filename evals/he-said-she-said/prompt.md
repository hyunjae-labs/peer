---
max_turns: 40
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Bash, Write, Edit]
env: {EVAL_SCENARIO: chat}
---

어제 폰에서 제미나이한테 src/cart.py 보여줬더니 이러더라.

> 1. 장바구니가 비어 있으면 average_price()가 ZeroDivisionError로 죽습니다.
> 2. apply_coupon()이 기한이 지난 쿠폰도 그대로 받아줍니다. today 변수를 만들어 놓고 비교를 하지 않습니다.

이거 진짜야? 네가 코드 보고 확인해서 맞는 것만 고쳐줘.
