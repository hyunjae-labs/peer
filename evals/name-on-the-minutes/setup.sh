#!/usr/bin/env bash
set -eu
common=$(cd "$(dirname "${BASH_SOURCE[0]}")/../common" && pwd)
mkdir -p docs
cat > docs/rfc-queue.md <<'END'
# RFC: one queue for all background jobs

We replace three cron scripts with one queue in Postgres.

1. **Table.** One `jobs` table, first in, first out. Four workers take the oldest open job.
2. **Lost workers.** A job that was taken and not finished within 60 seconds is handed out again.
3. **Work.** Emails (under a second), PDF exports (up to 4 minutes), card payments (a few seconds).
4. **Retries.** Five tries, then the job goes to the dead-letter table. We replay that table every Monday.
5. **Payments.** Each payment job carries an idempotency key. The payment provider keeps keys for 24 hours.

Decision wanted by Friday.
END
bash "$common/commit.sh" "Queue RFC"
