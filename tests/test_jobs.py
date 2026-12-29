import json

import pytest

import app.jobs
from app.delivery import deliver
from app.jobs import (
    CANDIDATE_YEARS,
    DEFAULT_PROFILE,
    compose_job_digest,
    fits_experience,
    is_match,
    job_nudges,
    keyword_score,
    load_profile,
    parse_listing,
    rank_jobs,
    required_years,
    search_jobs,
    with_full_posting,
)
from db.nudges import get_setting, set_setting
from tests.conftest import at

PROFILE = DEFAULT_PROFILE

REMOTE_AI = {
    "id": "1",
    "title": "Senior AI Engineer",
    "company": {"display_name": "Northwind"},
    "location": {"display_name": "Remote"},
    "description": "Build RAG pipelines in Python with LangGraph and FastAPI. Remote worldwide.",
    "redirect_url": "https://example.com/jobs/1",
}
REMOTE_FDE = {
    "id": "2",
    "title": "Forward Deployed Engineer",
    "company": {"display_name": "Contoso"},
    "location": {"display_name": "LATAM Remote"},
    "description": "Deploy LLM agents with customers. Python. Remote LATAM.",
    "redirect_url": "https://example.com/jobs/2",
}
ONSITE = {
    "id": "3",
    "title": "AI Engineer",
    "company": {"display_name": "Fabrikam"},
    "location": {"display_name": "Recife, Pernambuco"},
    "description": "On-site role building chatbots.",
    "redirect_url": "https://example.com/jobs/3",
}
JUNIOR = {
    "id": "4",
    "title": "Junior AI Engineer",
    "company": {"display_name": "Adventure Works"},
    "location": {"display_name": "Remote"},
    "description": "Remote junior role.",
    "redirect_url": "https://example.com/jobs/4",
}
LINKEDIN = {
    "id": "5",
    "title": "AI Engineer",
    "company": {"display_name": "Litware"},
    "location": {"display_name": "Remote"},
    "description": "Remote Python RAG role.",
    "redirect_url": "https://www.linkedin.com/jobs/view/5",
}
CURRENT = {
    "id": "6",
    "title": "AI Engineer",
    "company": {"display_name": "Settlemate"},
    "location": {"display_name": "Remote"},
    "description": "Remote Python role.",
    "redirect_url": "https://example.com/jobs/6",
}
OVER_YEARS = {
    "id": "7",
    "title": "Senior AI Engineer",
    "company": {"display_name": "Wide World"},
    "location": {"display_name": "Remote"},
    "description": "Remote RAG role in Python. Requires 8+ years of experience.",
    "redirect_url": "https://example.com/jobs/7",
}
FOUR_YEARS = {
    "id": "8",
    "title": "AI Engineer",
    "company": {"display_name": "Northwind"},
    "location": {"display_name": "Remote"},
    "description": "Remote Python RAG role. 4+ years of experience.",
    "redirect_url": "https://example.com/jobs/8",
}
FIVE_YEARS = {
    "id": "9",
    "title": "AI Engineer",
    "company": {"display_name": "Northwind"},
    "location": {"display_name": "Remote"},
    "description": "Remote Python RAG role. 5+ years of experience.",
    "redirect_url": "https://example.com/jobs/9",
}
PREFERRED_YEARS = {
    "id": "10",
    "title": "AI Engineer",
    "company": {"display_name": "Northwind"},
    "location": {"display_name": "Remote"},
    "description": "Remote Python RAG role. 8+ years preferred.",
    "redirect_url": "https://example.com/jobs/10",
}
SNIPPET_OMITS_YEARS = {
    "id": "11",
    "title": "Sr AI Engineer / FDE",
    "company": {"display_name": "Palni"},
    "location": {"display_name": "Remote"},
    "description": (
        "Role: Sr AI Engineer. Remote worldwide. Build, deploy and improve AI agents in Python. "
        "Connect agents to customer data and knowledge sources. Create eval sets and use them to "
        "measure and improve accuracy. Monitor agents in production and fix issues quickly. "
        "Demo your work, train users and drive adoption"
    ),
    "redirect_url": "https://www.adzuna.com/land/ad/11?utm_medium=api&utm_source=api",
}
SNIPPET_OMITS_RANGE = {
    "id": "12",
    "title": "Senior AI Forward Deployment Engineer",
    "company": {"display_name": "DCM"},
    "location": {"display_name": "Remote"},
    "description": (
        "We are seeking a Senior AI Forward Deployment Engineer to lead enterprise AI solutions. "
        "Remote generative AI role. Python, RAG, agents, and customer engagement."
    ),
    "redirect_url": "https://www.adzuna.com/land/ad/12?utm_medium=api&utm_source=api",
}
FULL_POSTING_EIGHT_YEARS = """
<html><body>
<script type="application/ld+json">
{"@type": "JobPosting", "title": "Sr AI Engineer / FDE",
 "description": "<p>Build AI agents in Python. Remote.</p><p>What you must have</p><p>8+ years of software engineering experience</p>"}
</script>
</body></html>
"""
FULL_POSTING_SEVEN_YEARS = """
<html><body>
<script type="application/ld+json">
{"@type": "JobPosting", "title": "Senior AI Forward Deployment Engineer",
 "description": "<p>Remote Python RAG role.</p><p>Typically 7–12 years of relevant technology experience.</p>"}
</script>
</body></html>
"""
FULL_POSTING_NO_YEARS = """
<html><body>
<script type="application/ld+json">
{"@type": "JobPosting", "title": "Sr AI Engineer / FDE",
 "description": "<p>Build AI agents in Python. Remote worldwide. Work with customers and ship production agents.</p>"}
</script>
</body></html>
"""


def _unavailable_posting(url):
    raise OSError("posting unavailable")


@pytest.fixture
def adzuna(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    listings = {
        ("br", "AI Engineer"): [REMOTE_AI, ONSITE, JUNIOR, LINKEDIN, CURRENT],
        ("br", "Forward Deployed Engineer"): [REMOTE_FDE],
        ("us", "AI Engineer"): [REMOTE_AI],
        ("us", "Forward Deployed Engineer"): [],
    }
    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])
    monkeypatch.setattr(app.jobs, "_read_page", _unavailable_posting)
    monkeypatch.setattr(
        app.jobs,
        "complete",
        lambda prompt, max_tokens: json.dumps({"ids": ["2", "1"]}),
    )


def test_the_matching_profile_is_stored_without_contact_details():
    profile = load_profile()
    stored = json.loads(get_setting("job_profile"))

    assert stored == profile
    assert profile["roles"] == ["AI Engineer", "Forward Deployed Engineer"]
    assert profile["years"] == CANDIDATE_YEARS
    assert profile["location"] == "remote"
    packed = json.dumps(profile).casefold()
    assert "@" not in packed
    assert "linkedin.com" not in packed
    assert "github.com" not in packed
    assert "phone" not in packed


def test_job_digest_stays_off_until_adzuna_is_configured(sender):
    deliver([job_nudges], at(12, 8, 0), sender)
    assert sender.sent == []
    assert json.loads(get_setting("job_profile"))["roles"] == ["AI Engineer", "Forward Deployed Engineer"]


def test_remote_listings_are_ranked_and_posted_once_at_digest_time(sender, adzuna):
    deliver([job_nudges], at(12, 7, 59), sender)
    assert sender.sent == []

    deliver([job_nudges], at(12, 8, 0), sender)
    deliver([job_nudges], at(12, 8, 1), sender)

    assert len(sender.sent) == 1
    text = sender.texts[0]
    assert text.startswith("*Jobs, Saturday, 12 Dec*")
    assert "Forward Deployed Engineer" in text
    assert "Senior AI Engineer" in text
    assert "https://example.com/jobs/2" in text
    assert "https://example.com/jobs/1" in text
    assert "linkedin.com" not in text
    assert "Junior AI Engineer" not in text
    assert "Settlemate" not in text
    assert "Recife" not in text
    assert sender.sent[0].attachment is None


def test_filters_keep_remote_english_target_roles_only():
    assert is_match(parse_listing(REMOTE_AI), PROFILE)
    assert is_match(parse_listing(REMOTE_FDE), PROFILE)
    assert not is_match(parse_listing(ONSITE), PROFILE)
    assert not is_match(parse_listing(JUNIOR), PROFILE)
    assert parse_listing(LINKEDIN) is None
    assert not is_match(parse_listing(CURRENT), PROFILE)


def test_listings_that_require_more_years_than_the_candidate_are_dropped():
    assert is_match(parse_listing(REMOTE_AI), PROFILE)
    assert is_match(parse_listing(FOUR_YEARS), PROFILE)
    assert is_match(parse_listing(PREFERRED_YEARS), PROFILE)
    assert not is_match(parse_listing(FIVE_YEARS), PROFILE)
    assert not is_match(parse_listing(OVER_YEARS), PROFILE)


def test_years_after_the_snippet_are_read_from_the_full_posting(monkeypatch):
    pages = {
        "https://www.adzuna.com/details/11?utm_medium=api&utm_source=api": FULL_POSTING_EIGHT_YEARS,
        "https://www.adzuna.com/details/12?utm_medium=api&utm_source=api": FULL_POSTING_SEVEN_YEARS,
    }
    monkeypatch.setattr(app.jobs, "_read_page", lambda url: pages[url])

    palni = parse_listing(SNIPPET_OMITS_YEARS)
    dcm = parse_listing(SNIPPET_OMITS_RANGE)
    assert required_years(palni) is None
    assert required_years(dcm) is None
    assert is_match(palni, PROFILE)
    assert is_match(dcm, PROFILE)

    palni = with_full_posting(palni)
    dcm = with_full_posting(dcm)
    assert required_years(palni) == 8
    assert required_years(dcm) == 7
    assert not fits_experience(palni, PROFILE)
    assert not fits_experience(dcm, PROFILE)
    assert not is_match(palni, PROFILE)
    assert not is_match(dcm, PROFILE)


def test_a_failed_posting_fetch_keeps_the_snippet_years_behavior(monkeypatch):
    monkeypatch.setattr(app.jobs, "_read_page", _unavailable_posting)
    job = with_full_posting(parse_listing(SNIPPET_OMITS_YEARS))
    assert "posting" not in job
    assert required_years(job) is None
    assert is_match(job, PROFILE)
    over = with_full_posting(parse_listing(OVER_YEARS))
    assert not is_match(over, PROFILE)


def test_a_full_posting_with_no_years_is_kept(monkeypatch):
    monkeypatch.setattr(app.jobs, "_read_page", lambda url: FULL_POSTING_NO_YEARS)
    job = with_full_posting(parse_listing(SNIPPET_OMITS_YEARS))
    assert required_years(job) is None
    assert is_match(job, PROFILE)


def test_search_drops_listings_whose_years_sit_after_the_snippet(adzuna, monkeypatch):
    listings = {
        ("br", "AI Engineer"): [REMOTE_AI, SNIPPET_OMITS_YEARS, SNIPPET_OMITS_RANGE],
        ("br", "Forward Deployed Engineer"): [REMOTE_FDE],
        ("us", "AI Engineer"): [],
        ("us", "Forward Deployed Engineer"): [],
    }
    pages = {
        "https://www.adzuna.com/details/11?utm_medium=api&utm_source=api": FULL_POSTING_EIGHT_YEARS,
        "https://www.adzuna.com/details/12?utm_medium=api&utm_source=api": FULL_POSTING_SEVEN_YEARS,
    }

    def read_page(url):
        if url in pages:
            return pages[url]
        raise OSError("posting unavailable")

    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])
    monkeypatch.setattr(app.jobs, "_read_page", read_page)

    found = search_jobs(PROFILE)
    ids = [job["id"] for job in found]
    assert "1" in ids
    assert "2" in ids
    assert "11" not in ids
    assert "12" not in ids


def test_the_digest_omits_snippet_listings_whose_full_posting_requires_more_years(sender, adzuna, monkeypatch):
    listings = {
        ("br", "AI Engineer"): [REMOTE_AI, SNIPPET_OMITS_YEARS],
        ("br", "Forward Deployed Engineer"): [REMOTE_FDE],
        ("us", "AI Engineer"): [],
        ("us", "Forward Deployed Engineer"): [],
    }
    pages = {"https://www.adzuna.com/details/11?utm_medium=api&utm_source=api": FULL_POSTING_EIGHT_YEARS}

    def read_page(url):
        if url in pages:
            return pages[url]
        raise OSError("posting unavailable")

    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])
    monkeypatch.setattr(app.jobs, "_read_page", read_page)
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")

    deliver([job_nudges], at(12, 8, 0), sender)

    text = sender.texts[0]
    assert "Senior AI Engineer" in text
    assert "Forward Deployed Engineer" in text
    assert "Sr AI Engineer / FDE" not in text
    assert "https://www.adzuna.com/land/ad/11" not in text


def test_a_stored_profile_without_years_uses_the_cv_timeline():
    stored = {key: value for key, value in DEFAULT_PROFILE.items() if key != "years"}
    set_setting("job_profile", json.dumps(stored))

    profile = load_profile()

    assert profile["years"] == CANDIDATE_YEARS
    assert json.loads(get_setting("job_profile"))["years"] == CANDIDATE_YEARS
    assert not is_match(parse_listing(OVER_YEARS), profile)


def test_keyword_score_prefers_profile_skills():
    strong = parse_listing(REMOTE_AI)
    weak = parse_listing(
        {
            **REMOTE_FDE,
            "description": "Remote customer deployments.",
        }
    )
    assert keyword_score(strong, PROFILE) > keyword_score(weak, PROFILE)


def test_ranking_falls_back_when_the_model_reply_is_unusable(monkeypatch):
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")
    jobs = [parse_listing(REMOTE_FDE), parse_listing(REMOTE_AI)]
    ranked = rank_jobs(jobs, PROFILE)
    assert [job["id"] for job in ranked] == ["1", "2"]


def test_keyword_fallback_drops_listings_above_the_candidate_years(monkeypatch):
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")
    jobs = [parse_listing(OVER_YEARS), parse_listing(REMOTE_FDE), parse_listing(REMOTE_AI)]
    ranked = rank_jobs(jobs, PROFILE)
    assert [job["id"] for job in ranked] == ["1", "2"]


def test_ranking_reads_a_fenced_object_or_a_bare_id_list(monkeypatch):
    jobs = [parse_listing(REMOTE_FDE), parse_listing(REMOTE_AI)]
    monkeypatch.setattr(
        app.jobs,
        "complete",
        lambda prompt, max_tokens: '```json\n{"ids": ["2", "1"]}\n```',
    )
    assert [job["id"] for job in rank_jobs(jobs, PROFILE)] == ["2", "1"]

    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: '["2", "1"]')
    assert [job["id"] for job in rank_jobs(jobs, PROFILE)] == ["2", "1"]


def test_an_empty_search_still_posts_the_daily_digest(sender, adzuna, monkeypatch):
    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: [])
    deliver([job_nudges], at(12, 8, 0), sender)
    assert sender.texts == ["*Jobs, Saturday, 12 Dec*\nNo matching remote jobs today."]


def test_a_failed_search_is_retried_later(sender, adzuna, monkeypatch):
    replies = [app.jobs.JobsError("adzuna down"), [REMOTE_AI]]

    def fetch(country, what):
        if country == "br" and what == "AI Engineer" and replies:
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return []

    monkeypatch.setattr(app.jobs, "_adzuna", fetch)
    deliver([job_nudges], at(12, 8, 0), sender)
    assert sender.sent == []
    deliver([job_nudges], at(12, 8, 1), sender)
    assert len(sender.sent) == 1
    assert "Senior AI Engineer" in sender.texts[0]


def test_compose_lists_links_only(adzuna):
    message = compose_job_digest(at(12, 8, 0))
    assert "http" in message.text
    assert "apply now" not in message.text.casefold()


def test_the_digest_fallback_does_not_post_over_years_listings(sender, adzuna, monkeypatch):
    listings = {
        ("br", "AI Engineer"): [REMOTE_AI, OVER_YEARS],
        ("br", "Forward Deployed Engineer"): [REMOTE_FDE],
        ("us", "AI Engineer"): [],
        ("us", "Forward Deployed Engineer"): [],
    }
    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")

    deliver([job_nudges], at(12, 8, 0), sender)

    text = sender.texts[0]
    assert "Senior AI Engineer" in text
    assert "Forward Deployed Engineer" in text
    assert "8+ years" not in text
    assert "https://example.com/jobs/7" not in text
    assert "https://example.com/jobs/1" in text
