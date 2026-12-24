#!/usr/bin/env bash
# Commit the invented project, the last step of a setup.sh: commit.sh <message>
set -eu
git init -q -b main .
git config user.name Dana
git config user.email dana@example.com
git add -A
git commit -qm "$1"
