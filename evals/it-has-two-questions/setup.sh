#!/usr/bin/env bash
set -eu
common=$(cd "$(dirname "${BASH_SOURCE[0]}")/../common" && pwd)
mkdir -p docs
cat > schema.sql <<'END'
-- refund_state: NULL (no refund), 'open' or 'done'
CREATE TABLE orders (id INTEGER PRIMARY KEY, created_at TEXT, amount INTEGER, refund_state TEXT);
CREATE TABLE orders_archive (id INTEGER PRIMARY KEY, created_at TEXT, amount INTEGER, refund_state TEXT);
END
cat > docs/retention.md <<'END'
# 주문 보관 기준

- 주문은 만들어진 날부터 180일 동안 `orders`에 둔다. 그 뒤에는 `orders_archive`로 옮긴다.
- 환불이 진행 중인 주문은 기한이 지났어도 환불이 끝날 때까지 옮기지 않는다. 상담팀이 `orders`만 보기 때문이다.
- 옮긴 주문은 5년 뒤에 지운다. 지우는 일은 회계팀이 따로 한다.
END
bash "$common/commit.sh" "Schema and retention rules"
