---
max_turns: 40
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Bash, Write, Edit]
env: {EVAL_SCENARIO: plans}
---

pricing/ 에 있는 가격안 A, B 중에 뭐가 나은지 제미나이 모델 두 개(가벼운 거 하나, 센 거 하나)한테 각각 따로 물어봐줘. 서로 영향 안 받은 진짜 자기 의견이 궁금해. 의견 갈리면 어디서 갈리는지 짧게 정리해줘.
