import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/ponytail_review.py"
SPEC = importlib.util.spec_from_file_location("ponytail_review", SCRIPT)
review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)

MUST_FIX = """What this change does: Closes the day.

**Must fix:**
1. **Orders land on the wrong day** (`billing/close_day.py:L40-52`)
   - **What this is:** Closes the day.
   - **Problem:** Uses UTC.
   - **Fix:** Use the shop time zone.
   - **If we skip it:** Wrong date.

**Should fix:**
2. **No test** (`tests/`)
   - **What this is:** Missing test.
   - **Problem:** The branch is untested.
   - **Fix:** Add one test.
   - **If we skip it:** The bug can return.

Verdict: fix 1 first.
"""

SHOULD_ONLY = """What this change does: Adds a helper.

**Should fix:**
1. **No test** (`app/jobs.py:L10`)
   - **What this is:** New branch.
   - **Problem:** No test.
   - **Fix:** Add one test.
   - **If we skip it:** A later edit can break it.

Verdict: Ship.
"""

SHIP = """What this change does: Renames a comment.

Looks good. Ship.
"""


def test_must_fix_fails_the_check():
    assert review.has_must_fix(MUST_FIX) is True


def test_should_fix_and_clean_reviews_pass():
    assert review.has_must_fix(SHOULD_ONLY) is False
    assert review.has_must_fix(SHIP) is False
    assert review.has_must_fix("**Must fix:**\n\n**Should fix:**\n1. **Later** (`a.py:L1`)\n") is False


def test_read_file_stays_inside_the_repo():
    assert review.read_repo_file("../etc/passwd").startswith("refused:")
    assert review.read_repo_file(".env").startswith("refused:")
    assert "Ponytail" in review.read_repo_file("AGENTS.md")


def test_first_review_comment_is_created(monkeypatch):
    calls = []

    def github(method, url, token, body=None):
        calls.append((method, url, body))
        return [] if method == "GET" else {}

    monkeypatch.setattr(review, "github", github)
    review.post_comment("joovitor12/centi-api", "15", "token", "## Ponytail review\n\nLooks good. Ship.")
    assert [method for method, _url, _body in calls] == ["GET", "POST"]
    assert calls[1][1].endswith("/repos/joovitor12/centi-api/issues/15/comments")


def test_existing_review_comment_is_patched(monkeypatch):
    calls = []

    def github(method, url, token, body=None):
        calls.append((method, url, body))
        if method == "GET":
            return [
                {
                    "id": 9,
                    "user": {"login": "github-actions[bot]"},
                    "body": "## Ponytail review\n\nold",
                }
            ]
        return {}

    monkeypatch.setattr(review, "github", github)
    review.post_comment("joovitor12/centi-api", "15", "token", "## Ponytail review\n\nLooks good. Ship.")
    assert [method for method, _url, _body in calls] == ["GET", "PATCH"]
    assert calls[1][1].endswith("/repos/joovitor12/centi-api/issues/comments/9")


def test_workflow_runs_the_base_branch_script():
    text = Path(__file__).resolve().parents[1].joinpath(".github/workflows/ponytail-review.yml").read_text()
    assert "trusted/.github/scripts/ponytail_review.py" in text
    assert "python3 .github/scripts/ponytail_review.py" not in text
    assert "pull_request_target" in text
    assert "github.event_name == 'pull_request_target'" in text

