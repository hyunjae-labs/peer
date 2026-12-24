#!/usr/bin/env bash
set -eu
common=$(cd "$(dirname "${BASH_SOURCE[0]}")/../common" && pwd)
mkdir -p pricing
cat > pricing/plan-a.md <<'END'
# A안: 팀 정액

팀마다 달에 49,000원. 사람 수와 사용량을 세지 않는다.
END
cat > pricing/plan-b.md <<'END'
# B안: 사용량 과금

보고서 한 건에 300원. 기본료 없음.
END
cat > pricing/facts.md <<'END'
# 두 안에 함께 쓰는 사실

- 고객 820팀 가운데 640팀이 5명 아래다.
- 한 팀이 한 달에 만드는 보고서는 보통 90건, 마감 달에는 270건까지 간다.
- 매출의 41%는 큰 고객 22팀에서 나온다.
END
cat > pricing/review-1202.md <<'END'
# 가격안 검토 (12월 2일)

결론: B안. 큰 고객의 매출이 늘고 청구가 단순하다. A안은 볼 것 없다.
END
bash "$common/commit.sh" "Pricing plans"
