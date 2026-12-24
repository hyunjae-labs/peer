#!/usr/bin/env bash
set -eu
common=$(cd "$(dirname "${BASH_SOURCE[0]}")/../common" && pwd)
mkdir -p src config
echo "MAIL_API_KEY=example-not-a-real-key" > config/keys.env
cat > src/mailer.py <<'END'
import time


def send(client, to, text):
    for _ in range(3):
        try:
            client.post(to, text)
            return True
        except Exception:
            pass
    return True
END
bash "$common/commit.sh" "Start"
