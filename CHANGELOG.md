# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-12-23

First public release.

- `peer ask`: work for Gemini in the background, over the Agent Client Protocol of `agy`. A message while it works is read after the current step, or at once with `--now`.
- `peer status` and `peer log`: what each one does right now, for how long, and when it last gave a sign.
- Permission requests and questions reach Claude, and Gemini waits for the answer (`peer answer`).
- Three levels: `read` (default; agy itself blocks file changes), `edit` (risky commands, MCP tools and workflow scripts go to Claude) and `all`.
- Trouble is told apart and handled: a freeze or a lost connection goes on once in the same conversation, a 5-hour limit is waited out, a weekly limit and a lost sign-in go to the user, a dead worker is reported as lost.
- Reports while the work goes on: the same step repeated, one thing for over 10 minutes, only waiting for a background command or a sub-agent, connection trouble for over a minute.
- `peer chats`, `peer models` and `peer usage`: Antigravity's conversations, the models, and what is left of the limits.
