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
