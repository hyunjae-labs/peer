# peer

**Claude Code에서 Gemini에게 일을 맡기는 플러그인입니다.** Gemini는 Google Antigravity CLI(`agy`)로 뒤에서 일하고, 단계마다 기록이 남아 무엇을 하는 중인지 언제든 볼 수 있습니다. Gemini가 허락이나 결정을 요청하면 Claude가 답하고, 일이 끝나거나 문제가 생기면 Claude가 깨어납니다.

함께 만든 도구: [scribe](https://github.com/hyunjae-labs/scribe)(배운 것 기록), [lore](https://github.com/hyunjae-labs/lore)(지난 대화 검색), [tendr](https://github.com/hyunjae-labs/tendr)(세션 재시작), [nod](https://github.com/hyunjae-labs/nod)(휴대폰으로 로그인)

**macOS·리눅스용입니다. Windows는 지원하지 않습니다.**

[English README](README.md) · [변경 기록](CHANGELOG.ko.md)

---

## 왜 만들었나

다른 모델의 의견, 조사, 보고서 교차검증은 쓸모 있지만 하나하나가 Claude의 컨텍스트를 크게 먹습니다. Gemini에게 맡기는 것은 쉽습니다. 어려운 것은 그다음입니다. 헤드리스 호출은 끝날 때까지 아무것도 보여 주지 않아서, 10분을 기다리고 보면 아무도 못 본 질문이었거나, 거절된 권한이었거나, 다 쓴 사용 한도였거나, 끊긴 연결이었습니다.

peer는 이것을 하나하나 보이게 합니다.

```
$ peer status
api-review: working 3m12s · run `npm test` (41s) · read 12, ran 3 · ~/code/my-app
pricing: WAITING FOR AN ANSWER 20s: may Gemini run `git push origin main`? · changed 2 · ~/code/shop
papers: working 1m05s · retrying: the network connection failed, try 3, next in 15s · ~/notes
```

(차례로: 3분째 일하는 중이고 `npm test` 를 41초째 실행, `git push` 허락을 20초째 기다림, 연결이 끊겨 15초 뒤 세 번째로 다시 시도.)

## 할 수 있는 것

- **무슨 일이 벌어지는지 한 줄로 봅니다.** 무엇을 생각하는지, 어떤 명령·파일인지, 보조 에이전트가 일하는지, 오류 뒤에 다시 시도하는지, 답을 기다리는지.
- **Claude를 필요한 때 한 번 깨웁니다.** 완료, 허락 요청, 질문, 같은 동작 반복, 10분 넘게 걸리는 일(한 번만), 연결 문제, 먹통, 다 쓴 사용 한도, 로그아웃을 서로 구분해 알려 줍니다.
- **Gemini가 답을 기다립니다.** `peer answer 이름 allow`, `deny "이유"`, 또는 질문의 답을 주면 하던 자리에서 이어 갑니다.
- **일하는 도중에 말을 걸 수 있습니다.** 지금 단계를 마치면 읽고, `--now` 를 붙이면 하던 차례를 멈추고 먼저 읽습니다.
- **따로 허락하지 않으면 읽기만 합니다.** 기본값에서는 agy가 파일 변경을 막고, 조회 명령만 실행됩니다. `--can edit` 는 그 폴더 안에서 일하게 하되 위험한 명령과 MCP 도구는 Claude에게 묻고, `--can all` 은 전부 허락합니다.
- **Gemini가 멈추면 peer가 한 번 다시 시작합니다.** Gemini 쪽에서 90초 동안 아무 신호가 없거나 연결이 끊기면, peer가 `agy`를 다시 실행해 같은 대화를 이어 갑니다. 그래도 또 멈추면 peer가 Claude를 깨워 알립니다. Gemini 사용 한도를 다 썼을 때는 6시간 안에 풀리면 peer가 기다렸다가 이어 갑니다.
- **Antigravity의 대화를 그대로 씁니다.** 앱이나 휴대폰에서 시작한 대화를 이어 갈 수 있고, Claude가 나눈 이야기도 거기서 볼 수 있습니다.

쓰는 법은 Claude에게 평소 말로 부탁하는 것입니다.

> 제미나이한테 이 설계 문서에서 틀린 곳을 찾게 해 줘 · 이 숫자들이 CSV와 맞는지 제미나이로 교차검증해 줘 · 이 모듈 테스트는 제미나이한테 맡겨 줘 · 제미나이 지금 뭐 해?

---

## 구조

<img src="docs/architecture-ko.png" width="520" alt="Claude Code가 peer.py ask를 백그라운드로 실행하고, 파일을 사이에 두고 워커가 ACP로 agy와 Gemini를 다루며, 종료 코드로 Claude를 깨우는 구조">

| 구성 요소 | 하는 일 | 기술 |
|---|---|---|
| `peer.py ask` | 일을 맡기고 끝날 때까지 기다림 | Python 표준 라이브러리 |
| 워커 | agy를 실행하고 이벤트를 기록, 권한과 멈춤을 판정 | 분리된 Python 프로세스, `flock` |
| agy | Gemini를 실행하는 구글의 CLI | ACP(JSON-RPC 2.0, stdin/stdout) |

- **화면을 읽지 않고 프로토콜로 통신합니다.** 터미널 화면을 읽는 방식은 상태를 추측해야 하고, `agy -p`는 권한 요청을 바로 거절하면서도 성공으로 끝납니다. ACP(Agent Client Protocol)에서는 권한 요청과 질문이 메시지로 오고, agy가 답을 기다립니다.
- **백그라운드 명령의 종료가 Claude를 깨웁니다.** `peer.py ask`는 완료, 권한 요청, 질문, 멈춤을 서로 다른 종료 코드와 글로 알리고 끝납니다.
- **워커는 셸이나 세션과 함께 죽지 않습니다.** Claude 세션을 닫아도 일이 이어지고, 결과는 `~/.claude/peer/<이름>/`에 남습니다.
- **읽기 전용은 agy의 권한 규칙으로 막습니다.** 프롬프트로 부탁하지 않습니다.

자세한 이야기는 [블로그 글](https://hyunjae-labs.github.io/posts/peer/)에, 정한 이유는 [docs/DESIGN.md](docs/DESIGN.md)(영어)에 있습니다.

---

## 설치

Claude Code에서:

```
/plugin marketplace add hyunjae-labs/clauder
/plugin install peer@clauder
```

[clauder](https://github.com/hyunjae-labs/clauder)는 peer를 만든 사람의 Claude Code 플러그인 모음입니다. 이미 추가해 두었다면 둘째 줄만 실행하면 됩니다.

macOS나 리눅스, Claude Code, `python3` 3.8 이상(표준 라이브러리만 씀), 그리고 설치하고 로그인한 Google Antigravity CLI `agy` 가 필요합니다. `agy` 는 `PATH`, 그다음 `~/.local/bin/agy` 에서 찾고, 다른 경로는 `PEER_AGY` 로 정합니다.

스킬을 직접 부를 때는 `/peer:peer` 입니다. 명령으로 직접 쓰려면 `python3 <스킬 폴더>/scripts/peer.py <명령>` 입니다.

---

## 명령

| 명령 | 하는 일 |
|---|---|
| `peer ask 이름 "글"` | 일을 맡기거나 일하는 도중에 말을 걸고, 기다립니다. `-` 는 표준 입력에서 읽습니다. `--can read\|edit\|all`, `--model ID`, `--dir 폴더`, `--new`, `--conv ID`, `--now`, `--report-every 초` |
| `peer answer 이름 allow` · `deny "이유"` · `"답"` · `skip` | 허락 요청이나 질문에 답합니다. `--report-every 초` |
| `peer wait 이름` | 중간 보고 뒤에 다시 기다립니다. `--report-every 초` |
| `peer status [이름]` · `peer log 이름 [-f]` | 지금 하는 일 / 최근 차례에 한 일을 시각과 함께 |
| `peer stop 이름` | 멈춥니다. 대화는 남습니다 |
| `peer chats [N]` · `peer models` · `peer usage` | Antigravity 대화 목록, 모델 목록, 남은 사용량 |

`ask`·`answer`·`wait` 의 종료 코드: 0 끝남(또는 아직 일하는 Gemini에게 말을 전함), 1 실패, 2 계속 일하는 중이지만 알 것이 있음, 3 답이 필요함.

Claude가 이것을 어떻게 다루는지는 [skills/peer/SKILL.md](skills/peer/SKILL.md)(영어)에 있습니다.

## 한계

- **Gemini만** `agy` 를 통해 지원합니다. macOS에서 agy 1.6.2로 확인했습니다. 리눅스에서는 가짜 agy를 쓰는 테스트만 돌렸습니다.
- **완전히 가두는 장치(샌드박스)는 아닙니다.** `edit`에서 먼저 묻는 명령은 정해진 규칙으로 가리므로, 스크립트 파일 안에서 하는 일까지 알아보지는 못합니다.
- **읽기 전용이 비밀 유지는 아닙니다.** Gemini는 폴더 밖이라도 사용자가 읽을 수 있는 파일은 모두 읽을 수 있고, 읽은 내용은 Google로 갑니다.
- **`edit` 는 격리 장치가 아닙니다.** 위험한 명령은 목록에 있는 글자 모양으로 알아봅니다. Gemini가 쓴 스크립트를 실행하면 사용자 권한으로 할 수 있는 일은 무엇이든 할 수 있습니다. 그것이 걱정되면 복사본이나 git worktree에서 쓰세요.
- **다 쓴 사용 한도와 로그아웃은 흉내 낸 오류로만 시험했습니다.** 일부러 만들 수 없기 때문입니다. 허락, 질문, 끊긴 연결, 먹통, 강제 종료, 긴 명령은 실제 Gemini로 시험했습니다.
- **Gemini의 보조 에이전트는 들여다볼 수 없습니다.** agy는 시작했다는 것만 알리고, 결과를 쓸 때까지 아무 말도 하지 않습니다. peer는 얼마나 됐는지를 보여 줍니다.
- **먹통을 알아차리는 데 90초가 걸립니다.** Gemini는 생각하는 동안 몇 초마다 신호를 보냅니다. 실행 중인 것이 없는데 90초 동안 신호가 없으면 같은 대화로 한 번 다시 시작합니다.
- agy의 [Agent Client Protocol](https://agentclientprotocol.com) 서버와, 모델 호출이 실패한 이유를 알기 위한 agy 로그에 기댑니다. agy 새 판이 둘 중 하나를 바꿀 수 있습니다.
- Google·Anthropic과 관계없는 개인 프로젝트입니다.

## 파일

모두 `~/.claude/peer/<이름>/` 에 있습니다. 지금 상태와, 차례마다 요청·답·한 일의 기록입니다. 폴더를 지우면 그 이름을 잊고, 대화는 Antigravity에 남습니다. `read` 와 `edit` 에서는 사용자의 agy 설정을 복사해 권한 규칙을 더한 것을 `~/.gemini/antigravity-cli/peer-read` 와 `peer-edit` 에 둡니다. 원래 설정은 건드리지 않습니다.

## 개발

```
skills/peer/SKILL.md              Claude가 읽는 안내
skills/peer/scripts/peer.py       명령
skills/peer/scripts/peer_lib/     worker(일하는 peer마다 하나), agy(프로토콜·로그·사용량), rules, store, view
tests/                            실제 명령을 가짜 agy로 시험
evals/                            안내를 읽은 Claude가 어떻게 하는지, 상황마다 폴더 하나
docs/DESIGN.md                    이렇게 만든 이유와 재 본 값(영어)
```

`ruff check`, `ruff format --check`, `uv run --no-project --with pytest --with pytest-xdist python -m pytest -q -n 4` 가 통과해야 합니다.

Claude가 스킬을 읽고 실제로 어떻게 하는지는 [`evals/`](evals/README.md)(영어)에서 잽니다. 실제로 겪은 상황마다 Claude Code 세션을 띄워 끝까지 시켜 보고, 그 결과도 함께 적어 둡니다.

## 라이선스

MIT
