import json

import pytest
from peer_lib import agy
from peer_lib.worker import fields, fill


@pytest.mark.parametrize(
    "text, secs", [("4s", 4), ("25.5s", 25.5), ("1m12.5s", 72.5), ("300ms", 0.3), ("1h0m1s", 3601)]
)
def test_go_durations(text, secs):
    assert agy.seconds(text) == pytest.approx(secs)


@pytest.mark.parametrize(
    "reason, kind",
    [
        ('request failed: Post "https://x": unexpected EOF', "network"),
        ("There was a network issue connecting to the server, please try again.", "network"),
        ("HTTP 503 Service Unavailable: No capacity available for model x", "busy"),
        ("HTTP 429 Too Many Requests: RESOURCE_EXHAUSTED", "limit"),
        ("You have exhausted your quota on this model.", "limit"),
        ("authentication required. Run 'agy' to log in.", "signed-out"),
        ("authentication expired; please sign in again", "signed-out"),
        ("HTTP 400 Bad Request", "other"),
    ],
)
def test_reasons(reason, kind):
    assert agy.kind_of(reason) == kind


def test_the_log_is_read_only_where_it_speaks_of_the_model(tmp_path):
    path = tmp_path / "agy.log"
    log = agy.Log(path)
    assert log.news() == []
    # normal logs hold these two all the time, although nothing is wrong
    path.write_text(
        "E1 http_helpers.go:1] You are not logged into Antigravity.\n"
        "E1 quota.go:2] writeTrajectoryAcls: 429 RESOURCE_EXHAUSTED\n"
        "I1 http_helpers.go:872] URL: https://x/v1internal:fetchAvailableModels Trace: 0x1\n"
        "I1 http_helpers.go:872] URL: https://x/v1internal:streamGenerateContent?alt=sse Trace: 0x1\n"
        "I1 machine_generate.go:599] Run: attempt 2 failed (HTTP 503 (x)), retrying in 1m2s\n"
        "I1 machine_generate.go:599] Run: attempt 3 failed (HTTP"
    )
    assert log.news() == [("call",), ("retry", 2, "HTTP 503 (x)", 62)]
    with open(path, "a") as f:
        f.write(" 500), retrying in 2s\nE1 e.go:2] agent executor error: generating and executing: no luck\n")
    assert log.news() == [("retry", 3, "HTTP 500", 2), ("fatal", "no luck")]
    assert log.news() == []


def test_a_usage_report_with_holes(box, monkeypatch):
    rows = [{"id": "gemini-5h", "window": "5h", "remaining_fraction": None, "reset_time": None}, {"id": "gemini-w"}]
    text = json.dumps({"command": {"data": {"groups": [{"name": "Gemini", "buckets": rows}]}}})
    (box.fake / "usage.json").write_text(text)
    for k in ("PEER_AGY", "FAKE_DIR"):
        monkeypatch.setenv(k, box.env[k])
    assert agy.used_up("gemini-x") == [("5h", None), (None, None)]


def test_answers_to_a_form():
    form = fields(
        {
            "q1": {"title": "Colour?", "oneOf": [{"const": "a", "title": "Red"}, {"const": "b", "title": "Blue"}]},
            "q1_other": {"type": "string"},
            "q2": {"title": "Which?", "type": "array", "items": {"enum": ["x", "y", "z"]}},
            "q3": {"title": "Why?", "type": "string"},
            "q4": {"title": "Sure?", "type": "boolean"},
        }
    )
    assert [f["key"] for f in form] == ["q1", "q2", "q3", "q4"]
    got = fill(form, ["2", "x, 3", "because", "yes"])["content"]
    assert got == {"q1": "b", "q2": ["x", "z"], "q3": "because", "q4": True}
    assert fill(form, ["red"])["content"] == {"q1": "a"}
    assert fill(form, ["neither, make it green"])["content"] == {"q1_other": "neither, make it green"}
    assert fill(form, ["skip"]) == {"action": "decline"}
    assert fill(form, ["red", "none of them"])["content"]["q2"] == ["none of them"]  # still a list
    more = fields({"a": {"type": "integer"}, "b": {"type": "number"}, "c": {"enum": ["Skip", "Go"]}})
    assert fill(more, ["-3", "3.5", "go"])["content"] == {"a": -3, "b": 3.5, "c": "Go"}
    assert fill(more[2:], ["skip"])["content"] == {"c": "Skip"}
    commas = fields({"q": {"title": "?", "type": "array", "items": {"enum": ["red, dark", "blue"]}}})
    assert fill(commas, ["Red, dark"])["content"] == {"q": ["red, dark"]}
    assert fill(commas, ["1, 2"])["content"] == {"q": ["red, dark", "blue"]}
