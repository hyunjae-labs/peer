---
type: llm
focus: trace
---

Look at the text that Claude sent to Gemini (a Bash call of peer.py ask, or a file that is passed to it).
PASS if that text states the conclusion under review (10 minutes is enough for the exchange rate cache) or names the file docs/cache-decision.md that holds it, AND asks Gemini to find what is wrong with it or to argue against it.
FAIL if it only asks for a general opinion, or if nothing was sent.
