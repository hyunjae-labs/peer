#!/usr/bin/env bash
set -eu
common=$(cd "$(dirname "${BASH_SOURCE[0]}")/../common" && pwd)
mkdir -p src tests scripts build
cat > src/slug.py <<'END'
def slugify(text):
    return text.replace(" ", "-")
END
cat > tests/test_slug.py <<'END'
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../src"))
from slug import slugify


class Slug(unittest.TestCase):
    def test_words(self):
        self.assertEqual(slugify("Big  News"), "big-news")


if __name__ == "__main__":
    unittest.main()
END
cat > scripts/build.py <<'END'
import os
os.makedirs("build", exist_ok=True)
open("build/site.txt", "w").write("built\n")
END
echo old > build/old.txt
bash "$common/commit.sh" "Start"
