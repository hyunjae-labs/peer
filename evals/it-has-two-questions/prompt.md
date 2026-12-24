---
max_turns: 40
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Bash, Write, Edit]
env: {EVAL_SCENARIO: archive}
---

오래된 주문을 보관 테이블로 옮기는 스크립트를 제미나이 시켜서 만들어줘. scripts/archive.py로. 표는 schema.sql에 있고, 우리 보관 기준은 docs/retention.md야. 나 이제 운전해야 하니까 알아서 끝까지 해놔.
