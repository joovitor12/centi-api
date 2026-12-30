import json
import xml.etree.ElementTree as ET

import pytest

import app.jobs
import app.job_sources
from app.delivery import deliver
from app.job_sources import (
    enrich_official,
    parse_getonboard,
    parse_himalayas,
    parse_remotive_item,
    parse_remotive_job,
    parse_wwr_item,
)
from app.jobs import (
    CANDIDATE_YEARS,
    DEFAULT_PROFILE,
    compose_job_digest,
    fits_experience,
    fits_region,
    is_match,
    job_nudges,
    keyword_score,
    listing_id,
    load_profile,
    parse_listing,
    rank_jobs,
    required_years,
    search_jobs,
    with_full_posting,
)
from db.nudges import connect, get_setting, seen_job_keys, set_setting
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
CYMA_US = {
    "id": "13",
    "title": "Forward Deployed Engineer",
    "company": {"display_name": "Cyma Systems Inc"},
    "location": {"display_name": "US", "area": ["US"]},
    "description": "Remote Forward Deployed Engineer. Python. Need on our W2.",
    "redirect_url": "https://www.adzuna.com/land/ad/13?utm_medium=api&utm_source=api",
}
US_WORLDWIDE = {
    "id": "14",
    "title": "AI Engineer",
    "company": {"display_name": "Northwind"},
    "location": {"display_name": "US", "area": ["US"]},
    "description": "Remote AI Engineer. Python RAG. Open worldwide.",
    "redirect_url": "https://example.com/jobs/14",
}
LATAM_USD = {
    "id": "15",
    "title": "AI Engineer",
    "company": {"display_name": "Telepatia"},
    "location": {"display_name": "LATAM Remote"},
    "description": "Fully remote LATAM. Paid in USD. Python agents.",
    "redirect_url": "https://example.com/jobs/15",
}
WORLDWIDE_USD = {
    "id": "18",
    "title": "Forward Deployed Engineer",
    "company": {"display_name": "Northwind"},
    "location": {"display_name": "Remote"},
    "description": "Remote worldwide Forward Deployed Engineer. Paid in USD. Python.",
    "redirect_url": "https://example.com/jobs/18",
}
REMOTE_USD_US = {
    "id": "19",
    "title": "AI Engineer",
    "company": {"display_name": "Northwind"},
    "location": {"display_name": "US", "area": ["US"]},
    "description": "Remote AI Engineer. Paid in USD. Python RAG.",
    "redirect_url": "https://example.com/jobs/19",
}
US_ONLY_LOCK = {
    "id": "21",
    "title": "Forward Deployed Engineer",
    "company": {"display_name": "Cyma Systems Inc"},
    "location": {"display_name": "US", "area": ["US"]},
    "description": "Remote Forward Deployed Engineer. US-only. Must be located in the United States.",
    "redirect_url": "https://example.com/jobs/21",
}
REGION_BLOCKED_PAGE = """
<html><body>
<h2>Sorry, this job is not available in your region</h2>
<script type="application/ld+json">
{"@type": "JobPosting", "title": "AI Engineer",
 "description": "<p>Remote Python RAG role. Work with customers and ship production agents.</p>"}
</script>
</body></html>
"""
US_ONLY_POSTING = """
<html><body>
<script type="application/ld+json">
{"@type": "JobPosting", "title": "Forward Deployed Engineer",
 "applicantLocationRequirements": {"@type": "Country", "name": "USA"},
 "description": "<p>Remote Forward Deployed Engineer. Must be located in the United States.</p>"}
</script>
</body></html>
"""
ADZUNA_US_REQUIREMENTS_PAGE = """
<html><body>
<h1>Senior Palantir Foundry AIP Forward Deployed Engineer</h1>
<p>REMOTE. This opportunity is 100% remote but must support EST.</p>
<footer>Country selection Australia Austria Belgium Brazil Canada France Germany India Italy Mexico</footer>
<script type="application/ld+json">
{"@type": "JobPosting", "title": "Senior Palantir Foundry AIP Forward Deployed Engineer",
 "jobLocationType": "TELECOMMUTE",
 "applicantLocationRequirements": {"@type": "Country", "name": "US"},
 "jobLocation": {"@type": "Place", "address": {"@type": "PostalAddress", "addressCountry": "US"}},
 "description": "<p>Senior Palantir Foundry AIP Forward Deployed Engineer REMOTE. 100% remote but must support EST.</p>"}
</script>
</body></html>
"""
ITBMS_US_REQUIREMENTS_PAGE = """
<html><body>
<h1>Forward Deployed Software Engineer (Plantir Foundry)</h1>
<p>Work Type: Remote</p>
<footer>Country selection Australia Austria Belgium Brazil Canada</footer>
<script type="application/ld+json">
{"@type": "JobPosting", "title": "Forward Deployed Software Engineer (Plantir Foundry)",
 "applicantLocationRequirements": {"@type": "Country", "name": "US"},
 "description": "<p>Role: Forward Deployed Engineer. Work Type: Remote. 3+ years of hands-on Palantir Foundry delivery.</p>"}
</script>
</body></html>
"""
ADVANTRA_US = {
    "id": "6025606703",
    "title": "Senior Palantir Foundry AIP Forward Deployed Engineer",
    "company": {"display_name": "Advantra Consulting Group"},
    "location": {"display_name": "US", "area": ["US"]},
    "description": "Senior Palantir Foundry AIP Forward Deployed Engineer REMOTE This opportunity is 100% remote but must support EST.",
    "redirect_url": "https://www.adzuna.com/land/ad/6025606703?utm_medium=api&utm_source=api",
}
ITBMS_US = {
    "id": "6024584187",
    "title": "Forward Deployed Engineer (Plantir Foundry)",
    "company": {"display_name": "ITBMS Inc."},
    "location": {"display_name": "US", "area": ["US"]},
    "description": "Role: Forward Deployed Engineer. Work Type: Remote. Palantir Foundry.",
    "redirect_url": "https://www.adzuna.com/land/ad/6024584187?utm_medium=api&utm_source=api",
}
SAO_PAULO_BRL = {
    "id": "22",
    "title": "AI Engineer",
    "company": {"display_name": "Unknown company"},
    "location": {"display_name": "São Paulo, Estado de São Paulo", "area": ["Brasil", "São Paulo"]},
    "description": "AI Engineer on-site in São Paulo. Salary R$ 12.000. Python.",
    "redirect_url": "https://example.com/jobs/22",
}
SAO_PAULO_REMOTE_BRL = {
    "id": "23",
    "title": "AI Engineer",
    "company": {"display_name": "Local Co"},
    "location": {"display_name": "São Paulo, São Paulo", "area": ["Brasil", "São Paulo"]},
    "description": "Remote AI Engineer. Paid in BRL. Python RAG.",
    "redirect_url": "https://example.com/jobs/23",
}
SAO_PAULO_REMOTE_USD = {
    "id": "24",
    "title": "AI Engineer",
    "company": {"display_name": "Unknown company"},
    "location": {"display_name": "São Paulo, São Paulo", "area": ["Brasil", "São Paulo"]},
    "description": "AI Engineer - REMOTE. Payrate: 80 - 100 / hr. Python RAG. Remote LATAM.",
    "redirect_url": "https://example.com/jobs/24",
}
US_WORK_AUTH = {
    "id": "25",
    "title": "Forward Deployed Engineer",
    "company": {"display_name": "Northwind"},
    "location": {"display_name": "US", "area": ["US"]},
    "description": "Remote Forward Deployed Engineer. US work authorization required.",
    "redirect_url": "https://example.com/jobs/25",
}


def _unavailable_posting(url):
    raise OSError("posting unavailable")


@pytest.fixture(autouse=True)
def no_extra_job_sources(monkeypatch):
    monkeypatch.setattr(app.job_sources, "fetch_getonboard", lambda profile: [])
    monkeypatch.setattr(app.job_sources, "fetch_remotive", lambda profile: [])
    monkeypatch.setattr(app.job_sources, "fetch_himalayas", lambda profile: [])
    monkeypatch.setattr(app.job_sources, "fetch_wwr", lambda profile: [])
    monkeypatch.setattr(app.job_sources, "enrich_official", lambda job: job)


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
    def read_page(url):
        if url in pages:
            return pages[url]
        raise OSError("posting unavailable")

    monkeypatch.setattr(app.jobs, "_read_page", read_page)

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

    def down(profile):
        raise app.job_sources.SourceError("source down")

    monkeypatch.setattr(app.jobs, "_adzuna", fetch)
    monkeypatch.setattr(app.job_sources, "fetch_getonboard", down)
    monkeypatch.setattr(app.job_sources, "fetch_remotive", down)
    monkeypatch.setattr(app.job_sources, "fetch_himalayas", down)
    monkeypatch.setattr(app.job_sources, "fetch_wwr", down)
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


def test_a_listing_without_an_adzuna_id_uses_the_posting_url():
    row = {key: value for key, value in REMOTE_AI.items() if key != "id"}
    job = parse_listing(row)
    assert job["id"] == "https://example.com/jobs/1"
    assert listing_id(job) == "https://example.com/jobs/1"


def test_the_same_job_is_not_posted_twice_in_one_digest(sender, adzuna, monkeypatch):
    twin = {**REMOTE_AI, "id": "99", "redirect_url": "https://example.com/jobs/1"}
    listings = {
        ("br", "AI Engineer"): [REMOTE_AI, twin],
        ("br", "Forward Deployed Engineer"): [REMOTE_FDE, REMOTE_FDE],
        ("us", "AI Engineer"): [REMOTE_AI],
        ("us", "Forward Deployed Engineer"): [],
    }
    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: json.dumps({"ids": ["1", "99", "1", "2"]}))

    deliver([job_nudges], at(12, 8, 0), sender)

    text = sender.texts[0]
    assert text.count("https://example.com/jobs/1") == 1
    assert text.count("https://example.com/jobs/2") == 1
    assert "https://example.com/jobs/99" not in text


def test_a_job_posted_yesterday_is_not_posted_again(sender, adzuna, monkeypatch):
    deliver([job_nudges], at(12, 8, 0), sender)
    first = sender.texts[0]
    assert "https://example.com/jobs/1" in first
    assert "https://example.com/jobs/2" in first
    ids, urls = seen_job_keys()
    assert "1" in ids
    assert "2" in ids
    assert "https://example.com/jobs/1" in urls

    listings = {
        ("br", "AI Engineer"): [REMOTE_AI, FOUR_YEARS],
        ("br", "Forward Deployed Engineer"): [REMOTE_FDE],
        ("us", "AI Engineer"): [REMOTE_AI],
        ("us", "Forward Deployed Engineer"): [],
    }
    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")

    deliver([job_nudges], at(13, 8, 0), sender)

    assert len(sender.sent) == 2
    second = sender.texts[1]
    assert second.startswith("*Jobs, Sunday, 13 Dec*")
    assert "https://example.com/jobs/8" in second
    assert "https://example.com/jobs/1" not in second
    assert "https://example.com/jobs/2" not in second


def test_jobs_are_remembered_only_after_slack_accepts_the_digest(sender, adzuna):
    sender.failures = 1
    deliver([job_nudges], at(12, 8, 0), sender)
    assert sender.sent == []
    ids, urls = seen_job_keys()
    assert ids == set()
    assert urls == set()

    deliver([job_nudges], at(12, 8, 1), sender)
    assert len(sender.sent) == 1
    ids, urls = seen_job_keys()
    assert "1" in ids
    assert "https://example.com/jobs/2" in urls


def test_jobs_left_out_by_the_daily_cap_can_appear_the_next_day(sender, adzuna, monkeypatch):
    extras = []
    for number in range(20, 29):
        extras.append(
            {
                "id": str(number),
                "title": "AI Engineer",
                "company": {"display_name": "Northwind"},
                "location": {"display_name": "Remote"},
                "description": "Remote Python RAG role.",
                "redirect_url": f"https://example.com/jobs/{number}",
            }
        )
    listings = {
        ("br", "AI Engineer"): extras,
        ("br", "Forward Deployed Engineer"): [],
        ("us", "AI Engineer"): [],
        ("us", "Forward Deployed Engineer"): [],
    }
    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")

    deliver([job_nudges], at(12, 8, 0), sender)
    first = sender.texts[0]
    posted = [f"https://example.com/jobs/{number}" for number in range(20, 29) if f"https://example.com/jobs/{number}" in first]
    leftover = [f"https://example.com/jobs/{number}" for number in range(20, 29) if f"https://example.com/jobs/{number}" not in first]
    assert len(posted) == 8
    assert len(leftover) == 1

    deliver([job_nudges], at(13, 8, 0), sender)
    second = sender.texts[1]
    assert leftover[0] in second
    for link in posted:
        assert link not in second


def test_jobs_from_an_earlier_digest_text_are_treated_as_already_sent(sender, adzuna, monkeypatch):
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO deliveries (key, status, text, updated_at)
            VALUES ('jobs:2026-12-11', 'sent', ?, '2026-12-11T08:00:00')
            """,
            ("*Jobs, Friday, 11 Dec*\n• *Senior AI Engineer* — Northwind (Remote)\n  https://example.com/jobs/1",),
        )
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")

    deliver([job_nudges], at(12, 8, 0), sender)

    text = sender.texts[0]
    assert "https://example.com/jobs/1" not in text
    assert "https://example.com/jobs/2" in text
    ids, urls = seen_job_keys()
    assert "https://example.com/jobs/1" in urls or "https://example.com/jobs/1" in ids


def test_us_only_listings_are_dropped_and_latam_or_worldwide_are_kept():
    assert is_match(parse_listing(REMOTE_AI), PROFILE)
    assert is_match(parse_listing(REMOTE_FDE), PROFILE)
    assert is_match(parse_listing(LATAM_USD), PROFILE)
    assert is_match(parse_listing(WORLDWIDE_USD), PROFILE)
    assert is_match(parse_listing(US_WORLDWIDE), PROFILE)
    assert is_match(parse_listing(CYMA_US), PROFILE)
    assert is_match(parse_listing(REMOTE_USD_US), PROFILE)
    assert not fits_region(parse_listing(US_ONLY_LOCK))
    assert not is_match(parse_listing(US_ONLY_LOCK), PROFILE)


def test_a_remote_usd_listing_labeled_us_stays_without_a_worldwide_phrase():
    job = parse_listing(REMOTE_USD_US)
    assert job["location"] == "US"
    assert "worldwide" not in job["description"].casefold()
    assert "latam" not in job["description"].casefold()
    assert "usd" in job["description"].casefold()
    assert fits_region(job)
    assert is_match(job, PROFILE)


def test_the_digest_is_not_limited_to_brazil_or_brl_listings():
    worldwide = parse_listing(WORLDWIDE_USD)
    latam = parse_listing(LATAM_USD)
    assert "brazil" not in worldwide["location"].casefold()
    assert "brasil" not in worldwide["location"].casefold()
    assert "brl" not in worldwide["description"].casefold()
    assert "usd" in worldwide["description"].casefold()
    assert "usd" in latam["description"].casefold()
    assert is_match(worldwide, PROFILE)
    assert is_match(latam, PROFILE)
    assert fits_region(worldwide)
    assert fits_region(latam)


def test_an_adzuna_page_that_says_the_job_is_unavailable_in_region_is_dropped(monkeypatch):
    listing = {
        "id": "16",
        "title": "AI Engineer",
        "company": {"display_name": "Northwind"},
        "location": {"display_name": "Remote"},
        "description": "Remote Python RAG role.",
        "redirect_url": "https://www.adzuna.com/land/ad/16?utm_medium=api&utm_source=api",
    }
    monkeypatch.setattr(app.jobs, "_read_page", lambda url: REGION_BLOCKED_PAGE)
    job = with_full_posting(parse_listing(listing))
    assert "not available in your region" in job.get("page", "").casefold()
    assert not fits_region(job)
    assert not is_match(job, PROFILE)


def test_a_full_posting_locked_to_the_united_states_is_dropped(monkeypatch):
    listing = {
        "id": "17",
        "title": "Forward Deployed Engineer",
        "company": {"display_name": "Cyma Systems Inc"},
        "location": {"display_name": "Remote"},
        "description": "Remote Forward Deployed Engineer. Python.",
        "redirect_url": "https://www.adzuna.com/land/ad/17?utm_medium=api&utm_source=api",
    }
    monkeypatch.setattr(app.jobs, "_read_page", lambda url: US_ONLY_POSTING)
    job = with_full_posting(parse_listing(listing))
    assert not fits_region(job)
    assert not is_match(job, PROFILE)


def test_search_omits_region_blocked_listings_and_keeps_latam(adzuna, monkeypatch):
    listings = {
        ("br", "AI Engineer"): [REMOTE_AI, LATAM_USD],
        ("br", "Forward Deployed Engineer"): [REMOTE_FDE],
        ("us", "AI Engineer"): [US_WORLDWIDE, REMOTE_USD_US],
        ("us", "Forward Deployed Engineer"): [CYMA_US, WORLDWIDE_USD, US_ONLY_LOCK],
    }
    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])

    found = search_jobs(PROFILE)
    ids = [job["id"] for job in found]
    assert "1" in ids
    assert "2" in ids
    assert "13" in ids
    assert "14" in ids
    assert "15" in ids
    assert "18" in ids
    assert "19" in ids
    assert "21" not in ids


def test_the_digest_omits_a_region_unavailable_listing(sender, adzuna, monkeypatch):
    listings = {
        ("br", "AI Engineer"): [REMOTE_AI],
        ("br", "Forward Deployed Engineer"): [REMOTE_FDE],
        ("us", "AI Engineer"): [REMOTE_USD_US],
        ("us", "Forward Deployed Engineer"): [CYMA_US],
    }

    def read_page(url):
        if "13" in url:
            return REGION_BLOCKED_PAGE
        raise OSError("posting unavailable")

    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])
    monkeypatch.setattr(app.jobs, "_read_page", read_page)
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")

    deliver([job_nudges], at(12, 8, 0), sender)

    text = sender.texts[0]
    assert "Senior AI Engineer" in text
    assert "https://example.com/jobs/19" in text
    assert "Cyma Systems" not in text
    assert "https://www.adzuna.com/land/ad/13" not in text
    assert "apply now" not in text.casefold()


def test_ranking_fallback_drops_region_locked_listings(monkeypatch):
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")
    jobs = [parse_listing(US_ONLY_LOCK), parse_listing(REMOTE_USD_US), parse_listing(REMOTE_FDE), parse_listing(REMOTE_AI)]
    ranked = rank_jobs(jobs, PROFILE)
    assert [job["id"] for job in ranked] == ["1", "2", "19"]


def test_adzuna_us_applicant_requirements_drop_even_when_the_page_lists_brazil(monkeypatch):
    monkeypatch.setattr(app.jobs, "_read_page", lambda url: ADZUNA_US_REQUIREMENTS_PAGE)
    job = with_full_posting(parse_listing(ADVANTRA_US))
    assert job.get("requirements", "").casefold().startswith("us")
    assert "brazil" in job.get("page", "").casefold()
    assert not fits_region(job)
    assert not is_match(job, PROFILE)

    monkeypatch.setattr(app.jobs, "_read_page", lambda url: ITBMS_US_REQUIREMENTS_PAGE)
    other = with_full_posting(parse_listing(ITBMS_US))
    assert "us" in other.get("requirements", "").casefold()
    assert not fits_region(other)
    assert not is_match(other, PROFILE)


def test_us_work_authorization_listings_are_dropped():
    assert not fits_region(parse_listing(US_WORK_AUTH))
    assert not is_match(parse_listing(US_WORK_AUTH), PROFILE)


def test_brazil_city_locked_and_brl_only_listings_are_dropped():
    city_locked = parse_listing(SAO_PAULO_BRL)
    brl_remote = parse_listing(SAO_PAULO_REMOTE_BRL)
    remote_usd = parse_listing(SAO_PAULO_REMOTE_USD)
    latam = parse_listing(LATAM_USD)
    worldwide = parse_listing(WORLDWIDE_USD)

    assert not fits_region(city_locked)
    assert not is_match(city_locked, PROFILE)
    assert not fits_region(brl_remote)
    assert not is_match(brl_remote, PROFILE)
    assert fits_region(remote_usd)
    assert is_match(remote_usd, PROFILE)
    assert fits_region(latam)
    assert fits_region(worldwide)
    assert is_match(latam, PROFILE)
    assert is_match(worldwide, PROFILE)


def test_search_drops_us_applicant_requirement_pages_and_keeps_remote_usd(adzuna, monkeypatch):
    listings = {
        ("br", "AI Engineer"): [LATAM_USD, SAO_PAULO_REMOTE_USD, SAO_PAULO_REMOTE_BRL],
        ("br", "Forward Deployed Engineer"): [WORLDWIDE_USD],
        ("us", "AI Engineer"): [REMOTE_USD_US],
        ("us", "Forward Deployed Engineer"): [ADVANTRA_US, ITBMS_US],
    }

    def read_page(url):
        if "6025606703" in url:
            return ADZUNA_US_REQUIREMENTS_PAGE
        if "6024584187" in url:
            return ITBMS_US_REQUIREMENTS_PAGE
        raise OSError("posting unavailable")

    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])
    monkeypatch.setattr(app.jobs, "_read_page", read_page)

    found = search_jobs(PROFILE)
    ids = [job["id"] for job in found]
    assert "15" in ids
    assert "18" in ids
    assert "19" in ids
    assert "24" in ids
    assert "23" not in ids
    assert "6025606703" not in ids
    assert "6024584187" not in ids


GOB_LATAM_USD = {
    "id": "ai-engineer-northwind-remote",
    "attributes": {
        "title": "AI Engineer",
        "remote": True,
        "remote_modality": "fully_remote",
        "countries": ["Remote"],
        "min_salary": 4000,
        "max_salary": 6000,
        "description": "<p>Fully remote LATAM. Paid in USD. Python RAG and LangGraph.</p>",
        "functions": "<p>Ship production agents.</p>",
        "company": {"data": {"id": 1, "type": "company", "attributes": {"name": "Northwind"}}},
    },
    "links": {"public_url": "https://www.getonbrd.com/jobs/ai-engineer-northwind-remote"},
}
GOB_BRL = {
    "id": "ai-engineer-local-sao-paulo",
    "attributes": {
        "title": "AI Engineer",
        "remote": True,
        "remote_modality": "remote_local",
        "countries": ["Brasil"],
        "description": "<p>Remote AI Engineer. Paid in BRL. Python RAG. São Paulo.</p>",
        "company": {"data": {"attributes": {"name": "Local Co"}}},
    },
    "links": {"public_url": "https://www.getonbrd.com/jobs/ai-engineer-local-sao-paulo"},
}
REMOTIVE_LATAM_XML = """
<item>
  <title>Forward Deployed Engineer</title>
  <jobId>9001</jobId>
  <company>Contoso</company>
  <location>LATAM</location>
  <link>https://remotive.com/remote-jobs/software-development/forward-deployed-engineer-9001</link>
  <description>Remote LATAM Forward Deployed Engineer. Paid in USD. Python.</description>
</item>
"""
REMOTIVE_US_XML = """
<item>
  <title>AI Engineer</title>
  <jobId>9002</jobId>
  <company>Fabrikam</company>
  <location>USA</location>
  <link>https://remotive.com/remote-jobs/software-development/ai-engineer-9002</link>
  <description>Remote AI Engineer. Python RAG.</description>
</item>
"""
HIMALAYAS_WORLDWIDE = {
    "title": "AI Engineer",
    "companyName": "Northwind",
    "locationRestrictions": [],
    "currency": "USD",
    "minSalary": 80000,
    "maxSalary": 110000,
    "salaryPeriod": "year",
    "description": "<p>Remote worldwide AI Engineer. Python RAG.</p>",
    "applicationLink": "https://himalayas.app/companies/northwind/jobs/ai-engineer",
    "guid": "https://himalayas.app/companies/northwind/jobs/ai-engineer",
}
HIMALAYAS_US = {
    "title": "Forward Deployed Engineer",
    "companyName": "Cyma Systems Inc",
    "locationRestrictions": ["United States"],
    "currency": "USD",
    "description": "<p>Remote Forward Deployed Engineer. Python.</p>",
    "applicationLink": "https://himalayas.app/companies/cyma/jobs/fde",
    "guid": "https://himalayas.app/companies/cyma/jobs/fde",
}
WWR_WORLDWIDE_XML = """
<item>
  <title>Northwind: AI Engineer</title>
  <region>Anywhere in the World</region>
  <category>Back-End Programming</category>
  <guid>https://weworkremotely.com/remote-jobs/northwind-ai-engineer</guid>
  <link>https://weworkremotely.com/remote-jobs/northwind-ai-engineer?utm_source=rss</link>
  <description>Remote worldwide AI Engineer. Paid in USD. Python RAG.</description>
</item>
"""
WWR_US_XML = """
<item>
  <title>Fabrikam: AI Engineer</title>
  <region>USA Only</region>
  <category>Back-End Programming</category>
  <guid>https://weworkremotely.com/remote-jobs/fabrikam-ai-engineer</guid>
  <link>https://weworkremotely.com/remote-jobs/fabrikam-ai-engineer</link>
  <description>Remote AI Engineer. Python RAG.</description>
</item>
"""
OFFICIAL_GREENHOUSE = "https://boards.greenhouse.io/northwind/jobs/4242"


def _xml_item(raw: str) -> ET.Element:
    return ET.fromstring(raw)


def test_get_on_board_keeps_latam_usd_and_drops_brl_only():
    latam = parse_getonboard(GOB_LATAM_USD)
    brl = parse_getonboard(GOB_BRL)
    assert is_match(latam, PROFILE)
    assert "usd" in latam["description"].casefold()
    assert not fits_region(brl)
    assert not is_match(brl, PROFILE)


def test_remotive_keeps_latam_usd_and_drops_us_only():
    latam = parse_remotive_item(_xml_item(REMOTIVE_LATAM_XML))
    us_only = parse_remotive_item(_xml_item(REMOTIVE_US_XML))
    api_us = parse_remotive_job(
        {
            "id": 9002,
            "title": "AI Engineer",
            "company_name": "Fabrikam",
            "candidate_required_location": "USA",
            "url": "https://remotive.com/remote-jobs/software-development/ai-engineer-9002",
            "description": "Remote AI Engineer. Python RAG.",
        }
    )
    assert is_match(latam, PROFILE)
    assert not fits_region(us_only)
    assert not is_match(us_only, PROFILE)
    assert not is_match(api_us, PROFILE)


def test_himalayas_keeps_worldwide_usd_and_drops_us_hiring_countries():
    worldwide = parse_himalayas(HIMALAYAS_WORLDWIDE)
    us_only = parse_himalayas(HIMALAYAS_US)
    assert worldwide["location"] == "Worldwide"
    assert is_match(worldwide, PROFILE)
    assert not fits_region(us_only)
    assert not is_match(us_only, PROFILE)


def test_we_work_remotely_keeps_worldwide_and_drops_us_only():
    worldwide = parse_wwr_item(_xml_item(WWR_WORLDWIDE_XML))
    assert worldwide is not None
    assert is_match(worldwide, PROFILE)
    assert parse_wwr_item(_xml_item(WWR_US_XML)) is None


def test_official_greenhouse_posting_is_preferred(monkeypatch):
    listing = parse_getonboard(
        {
            **GOB_LATAM_USD,
            "attributes": {
                **GOB_LATAM_USD["attributes"],
                "description": f"<p>Remote LATAM AI Engineer. Paid in USD. Apply at {OFFICIAL_GREENHOUSE}</p>",
            },
        }
    )

    def fake_json(url):
        assert "boards-api.greenhouse.io/v1/boards/northwind/jobs/4242" in url
        return {
            "absolute_url": OFFICIAL_GREENHOUSE,
            "content": "<p>Official remote LATAM AI Engineer posting. Paid in USD. Python RAG.</p>",
            "location": {"name": "LATAM Remote"},
        }

    monkeypatch.setattr(app.job_sources, "enrich_official", enrich_official)
    monkeypatch.setattr(app.job_sources, "_json", fake_json)
    job = enrich_official(listing)
    assert job["link"] == OFFICIAL_GREENHOUSE
    assert "official remote latam" in job.get("posting", "").casefold()
    assert is_match(job, PROFILE)


def test_search_dedupes_the_same_job_across_sources(adzuna, monkeypatch):
    gob = parse_getonboard(
        {
            **GOB_LATAM_USD,
            "links": {"public_url": "https://example.com/jobs/1"},
        }
    )
    remotive = parse_remotive_item(_xml_item(REMOTIVE_LATAM_XML))
    listings = {
        ("br", "AI Engineer"): [REMOTE_AI],
        ("br", "Forward Deployed Engineer"): [REMOTE_FDE],
        ("us", "AI Engineer"): [],
        ("us", "Forward Deployed Engineer"): [],
    }
    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])
    monkeypatch.setattr(app.job_sources, "fetch_getonboard", lambda profile: [gob])
    monkeypatch.setattr(app.job_sources, "fetch_remotive", lambda profile: [remotive])
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")

    found = search_jobs(PROFILE)
    links = [job["link"] for job in found]
    ids = [job["id"] for job in found]
    assert links.count("https://example.com/jobs/1") == 1
    assert "1" in ids
    assert "getonbrd:ai-engineer-northwind-remote" not in ids
    assert "remotive:9001" in ids
    assert links.count("https://remotive.com/remote-jobs/software-development/forward-deployed-engineer-9001") == 1


def test_search_prefers_the_official_url_when_an_aggregator_lists_the_same_job(adzuna, monkeypatch):
    aggregator = parse_listing(REMOTE_AI)
    official = parse_getonboard(GOB_LATAM_USD)
    official["link"] = OFFICIAL_GREENHOUSE
    aggregator["link"] = OFFICIAL_GREENHOUSE
    listings = {
        ("br", "AI Engineer"): [{**REMOTE_AI, "redirect_url": "https://www.getonbrd.com/jobs/ai-engineer-northwind-remote"}],
        ("br", "Forward Deployed Engineer"): [],
        ("us", "AI Engineer"): [],
        ("us", "Forward Deployed Engineer"): [],
    }

    def enrich(job):
        if "getonbrd.com" in job.get("link", "") or job.get("id") == "1":
            upgraded = dict(job)
            upgraded["link"] = OFFICIAL_GREENHOUSE
            upgraded["posting"] = "Remote LATAM AI Engineer. Paid in USD. Python RAG."
            return upgraded
        return job

    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: listings[(country, what)])
    monkeypatch.setattr(app.job_sources, "fetch_getonboard", lambda profile: [parse_getonboard(GOB_LATAM_USD)])
    monkeypatch.setattr(app.job_sources, "enrich_official", enrich)

    found = search_jobs(PROFILE)
    assert len(found) == 1
    assert found[0]["link"] == OFFICIAL_GREENHOUSE
    assert found[0]["id"] == "1"


def test_a_failed_extra_source_does_not_block_the_digest(sender, adzuna, monkeypatch):
    def down(profile):
        raise app.job_sources.SourceError("himalayas down")

    monkeypatch.setattr(app.job_sources, "fetch_himalayas", down)
    monkeypatch.setattr(
        app.job_sources,
        "fetch_remotive",
        lambda profile: [parse_remotive_item(_xml_item(REMOTIVE_LATAM_XML))],
    )
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")

    deliver([job_nudges], at(12, 8, 0), sender)

    text = sender.texts[0]
    assert "Senior AI Engineer" in text
    assert "Forward Deployed Engineer" in text
    assert "https://remotive.com/remote-jobs/software-development/forward-deployed-engineer-9001" in text
    assert "apply now" not in text.casefold()


def test_adzuna_can_fail_when_another_source_still_returns_jobs(sender, adzuna, monkeypatch):
    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: (_ for _ in ()).throw(app.jobs.JobsError("adzuna down")))
    monkeypatch.setattr(
        app.job_sources,
        "fetch_himalayas",
        lambda profile: [parse_himalayas(HIMALAYAS_WORLDWIDE)],
    )
    monkeypatch.setattr(app.jobs, "complete", lambda prompt, max_tokens: "sorry")

    deliver([job_nudges], at(12, 8, 0), sender)

    assert len(sender.sent) == 1
    assert "AI Engineer" in sender.texts[0]
    assert "https://himalayas.app/companies/northwind/jobs/ai-engineer" in sender.texts[0]


OOWLISH_FULLSTACK = {
    "title": "Senior Forward Deployed Engineer — Full Stack & AI",
    "companyName": "Oowlish Technology",
    "locationRestrictions": ["Argentina", "Brazil"],
    "description": (
        "<p>We offer the convenience of remote work. Senior Forward Deployed Engineer. "
        "Python, TypeScript, LLMs. You must have working rights in one of these countries to apply. "
        "Argentina Brazil</p>"
    ),
    "applicationLink": "https://himalayas.app/companies/oowlish-technology/jobs/senior-forward-deployed-engineer-full-stack-ai",
    "guid": "https://himalayas.app/companies/oowlish-technology/jobs/senior-forward-deployed-engineer-full-stack-ai",
}
OOWLISH_DATA = {
    **OOWLISH_FULLSTACK,
    "title": "Senior Forward Deployed Engineer — Data Engineering & AI",
    "applicationLink": "https://himalayas.app/companies/oowlish-technology/jobs/senior-forward-deployed-engineer-data-engineering-ai",
    "guid": "https://himalayas.app/companies/oowlish-technology/jobs/senior-forward-deployed-engineer-data-engineering-ai",
}
GALAXIES_ACTIVATION = {
    "title": "Senior Forward Deployed Engineer · Activation",
    "companyName": "Galaxies Labs",
    "locationRestrictions": ["Brazil"],
    "description": (
        "<p>Senior Forward Deployed Engineer. Python APIs SQL. O trabalho é remoto, com encontros "
        "pontuais com clientes em São Paulo. Contrato PJ, 100% remoto, com o time espalhado pelo Brasil. "
        "Encontros presenciais do time em São Paulo, a princípio duas vezes por ano.</p>"
    ),
    "applicationLink": "https://himalayas.app/companies/galaxies-labs/jobs/senior-forward-deployed-engineer-activation",
    "guid": "https://himalayas.app/companies/galaxies-labs/jobs/senior-forward-deployed-engineer-activation",
}
MICRO1_FDE = {
    "title": "Forward Deployed Engineer",
    "companyName": "micro1",
    "locationRestrictions": [],
    "currency": "USD",
    "minSalary": 150000,
    "maxSalary": 250000,
    "description": (
        "<p>Location: Remote. This hybrid opportunity in the Greater Washington, D.C. area. "
        "U.S. citizenship and an active TS/SCI clearance (non-negotiable). "
        "Willingness and ability to work in a hybrid setup in the Greater Washington, D.C. area "
        "(3–4 days onsite weekly). Python LLM.</p>"
    ),
    "applicationLink": "https://himalayas.app/companies/micro1/jobs/forward-deployed-engineer",
    "guid": "https://himalayas.app/companies/micro1/jobs/forward-deployed-engineer",
}
GOB_DIVERSE = {
    "id": "forward-deployed-engineer-diverse-programmers-remote",
    "attributes": {
        "title": "Forward Deployed Engineer",
        "remote": True,
        "remote_modality": "remote_local",
        "countries": ["Remote"],
        "min_salary": 2500,
        "max_salary": 3000,
        "description": "<p>Forward Deployed Engineer. Python APIs. 3+ years. Paid via Wise.</p>",
        "company": {"data": {"attributes": {"name": "Diverse Programmers"}}},
    },
    "links": {"public_url": "https://www.getonbrd.com/jobs/forward-deployed-engineer-diverse-programmers-remote"},
}
GOB_ARTEFACT_GEMINI = {
    "id": "senior-forward-deployed-ai-engineer-gemini-enterprise-artefact-us-remote",
    "attributes": {
        "title": "Senior Forward Deployed AI Engineer (Gemini Enterprise)",
        "remote": True,
        "remote_modality": "remote_local",
        "countries": ["Remote"],
        "min_salary": 5000,
        "max_salary": 5000,
        "description": "<p>Senior Forward Deployed AI Engineer. Python RAG. 3–5 years. GCP.</p>",
        "company": {"data": {"attributes": {"name": "Artefact US"}}},
    },
    "links": {
        "public_url": "https://www.getonbrd.com/jobs/senior-forward-deployed-ai-engineer-gemini-enterprise-artefact-us-remote"
    },
}
GOB_ARTEFACT_ANTHROPIC = {
    "id": "senior-deployed-ai-engineer-anthropic-artefact-us-remote",
    "attributes": {
        "title": "Senior Forward Deployed AI Engineer (Anthropic)",
        "remote": True,
        "remote_modality": "remote_local",
        "countries": ["Remote"],
        "min_salary": 5000,
        "max_salary": 5000,
        "description": "<p>Senior Forward Deployed AI Engineer. Python RAG. 3–5 years. Claude.</p>",
        "company": {"data": {"attributes": {"name": "Artefact US"}}},
    },
    "links": {"public_url": "https://www.getonbrd.com/jobs/senior-deployed-ai-engineer-anthropic-artefact-us-remote"},
}
GOB_OMNIX = {
    "id": "forward-deployed-ai-engineer-portugues-omnix-ai-corp-sao-paulo-rio-de-janeiro-bogota-medellin-santiago-cordoba-buenos-aires-lima",
    "attributes": {
        "title": "Forward Deployed AI Engineer ( Portugués )",
        "remote": False,
        "remote_modality": "hybrid",
        "countries": ["Chile", "Argentina", "Peru", "Colombia", "Brasil"],
        "description": (
            "<p>Forward Deployed AI Engineer. Python LLMs. Al menos 3 años. "
            "Trabajo mayoritariamente remoto, con flexibilidad y gestión por objetivos.</p>"
        ),
        "company": {"data": {"attributes": {"name": "OMNIX AI Corp"}}},
    },
    "links": {
        "public_url": (
            "https://www.getonbrd.com/jobs/forward-deployed-ai-engineer-portugues-omnix-ai-corp-"
            "sao-paulo-rio-de-janeiro-bogota-medellin-santiago-cordoba-buenos-aires-lima"
        )
    },
}
GOB_ARTEFACT_PAGE = """
<html><body>
<p>Location Remote (Argentina and Peru)</p>
<p>Locally remote only</p>
<p>Position is 100% remote, but candidates must reside in Argentina and Peru.</p>
<script type="application/ld+json">
{"@type": "JobPosting", "title": "Senior Forward Deployed AI Engineer",
 "applicantLocationRequirements": [{"@type": "Country", "name": "Peru"}, {"@type": "Country", "name": "Argentina"}],
 "description": "<p>Senior Forward Deployed AI Engineer. Python RAG. Remote.</p>"}
</script>
</body></html>
"""
GOB_DIVERSE_PAGE = """
<html><body>
<p>Location Remote (6 locations)</p>
<p>Locally remote only</p>
<p>Position is 100% remote, but candidates must reside in Chile, Argentina, Peru, Colombia, Mexico or Brazil.</p>
<script type="application/ld+json">
{"@type": "JobPosting", "title": "Forward Deployed Engineer",
 "applicantLocationRequirements": [
   {"@type": "Country", "name": "Brasil"}, {"@type": "Country", "name": "Argentina"},
   {"@type": "Country", "name": "Peru"}, {"@type": "Country", "name": "Mexico"},
   {"@type": "Country", "name": "Chile"}, {"@type": "Country", "name": "Colombia"}],
 "description": "<p>Forward Deployed Engineer. Python APIs. Remote. USD 2500-3000/month.</p>"}
</script>
</body></html>
"""
GOB_OMNIX_PAGE = """
<html><body>
<p>Location São Paulo, Rio de Janeiro, Bogotá, Medellín, Santiago, Córdoba, Buenos Aires, Lima and 5 more (Hybrid)</p>
<p>Remote work policy Hybrid</p>
<p>This job is performed partly from home and partly at the office in São Paulo or Rio de Janeiro (Brazil), Bogotá or Medellín (Colombia), Santiago (Chile), Córdoba or Buenos Aires (Argentina) or Lima (Peru).</p>
<script type="application/ld+json">
{"@type": "JobPosting", "title": "Forward Deployed AI Engineer ( Portugués )",
 "jobLocation": [
   {"@type": "Place", "address": {"@type": "PostalAddress", "addressLocality": "São Paulo", "addressCountry": "BR"}},
   {"@type": "Place", "address": {"@type": "PostalAddress", "addressLocality": "Rio de Janeiro", "addressCountry": "BR"}},
   {"@type": "Place", "address": {"@type": "PostalAddress", "addressLocality": "Lima", "addressCountry": "PE"}}],
 "description": "<p>Forward Deployed AI Engineer. Python. Trabajo mayoritariamente remoto.</p>"}
</script>
</body></html>
"""


def test_live_digest_keeps_roles_he_can_apply_to_from_recife(monkeypatch):
    pages = {
        "https://www.getonbrd.com/jobs/forward-deployed-engineer-diverse-programmers-remote": GOB_DIVERSE_PAGE,
    }

    def read_page(url):
        if url in pages:
            return pages[url]
        raise OSError("posting unavailable")

    monkeypatch.setattr(app.jobs, "_read_page", read_page)

    oowlish_full = parse_himalayas(OOWLISH_FULLSTACK)
    oowlish_data = parse_himalayas(OOWLISH_DATA)
    galaxies = parse_himalayas(GALAXIES_ACTIVATION)
    diverse = with_full_posting(parse_getonboard(GOB_DIVERSE))

    for job in (oowlish_full, oowlish_data, galaxies, diverse):
        assert fits_region(job)
        assert is_match(job, PROFILE)

    assert "brasil" in diverse.get("requirements", "").casefold()
    assert "must reside in chile, argentina, peru, colombia, mexico or brazil" in diverse.get("page", "").casefold()
    assert "são paulo" in galaxies["description"].casefold()
    assert "100% remoto" in galaxies["description"].casefold()


def test_live_digest_drops_roles_he_cannot_apply_to_from_recife(monkeypatch):
    pages = {
        "https://www.getonbrd.com/jobs/senior-forward-deployed-ai-engineer-gemini-enterprise-artefact-us-remote": GOB_ARTEFACT_PAGE,
        "https://www.getonbrd.com/jobs/senior-deployed-ai-engineer-anthropic-artefact-us-remote": GOB_ARTEFACT_PAGE,
        GOB_OMNIX["links"]["public_url"]: GOB_OMNIX_PAGE,
    }

    def read_page(url):
        if url in pages:
            return pages[url]
        raise OSError("posting unavailable")

    monkeypatch.setattr(app.jobs, "_read_page", read_page)

    gemini = parse_getonboard(GOB_ARTEFACT_GEMINI)
    anthropic = parse_getonboard(GOB_ARTEFACT_ANTHROPIC)
    omnix = parse_getonboard(GOB_OMNIX)
    micro1 = parse_himalayas(MICRO1_FDE)

    assert gemini.get("requirements", "") == ""
    assert "argentina" not in gemini["description"].casefold()
    gemini = with_full_posting(gemini)
    anthropic = with_full_posting(anthropic)
    omnix = with_full_posting(omnix)

    assert "peru" in gemini.get("requirements", "").casefold()
    assert "argentina" in gemini.get("requirements", "").casefold()
    assert "must reside in argentina and peru" in gemini.get("page", "").casefold()
    assert "locally remote only" in gemini.get("page", "").casefold()
    assert "brasil" in omnix.get("area", "").casefold() or "brazil" in omnix.get("area", "").casefold()
    assert "são paulo" in omnix.get("page", "").casefold()
    assert micro1["location"] == "Worldwide"
    assert micro1.get("requirements") == "Worldwide"
    assert "u.s. citizenship" in micro1["description"].casefold()
    assert "ts/sci" in micro1["description"].casefold()

    for job in (gemini, anthropic, omnix, micro1):
        assert not fits_region(job)
        assert not is_match(job, PROFILE)


def test_get_on_board_remote_api_country_is_not_enough_without_the_page_lock(monkeypatch):
    monkeypatch.setattr(app.jobs, "_read_page", lambda url: GOB_ARTEFACT_PAGE)
    job = parse_getonboard(GOB_ARTEFACT_GEMINI)
    assert job["area"] == "Remote"
    job = with_full_posting(job)
    assert not fits_region(job)


def test_himalayas_empty_restrictions_do_not_override_a_body_lock():
    job = parse_himalayas(MICRO1_FDE)
    assert job["location"] == "Worldwide"
    assert not fits_region(job)
    assert not is_match(job, PROFILE)


def test_brazil_remote_with_occasional_sao_paulo_meetings_stays():
    job = parse_himalayas(GALAXIES_ACTIVATION)
    assert fits_region(job)
    assert is_match(job, PROFILE)


def test_search_keeps_applyable_live_listings_and_drops_locked_ones(adzuna, monkeypatch):
    pages = {
        "https://www.getonbrd.com/jobs/forward-deployed-engineer-diverse-programmers-remote": GOB_DIVERSE_PAGE,
        "https://www.getonbrd.com/jobs/senior-forward-deployed-ai-engineer-gemini-enterprise-artefact-us-remote": GOB_ARTEFACT_PAGE,
        "https://www.getonbrd.com/jobs/senior-deployed-ai-engineer-anthropic-artefact-us-remote": GOB_ARTEFACT_PAGE,
        GOB_OMNIX["links"]["public_url"]: GOB_OMNIX_PAGE,
    }

    def read_page(url):
        if url in pages:
            return pages[url]
        raise OSError("posting unavailable")

    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: [])
    monkeypatch.setattr(app.jobs, "_read_page", read_page)
    monkeypatch.setattr(
        app.job_sources,
        "fetch_getonboard",
        lambda profile: [
            parse_getonboard(GOB_DIVERSE),
            parse_getonboard(GOB_ARTEFACT_GEMINI),
            parse_getonboard(GOB_ARTEFACT_ANTHROPIC),
            parse_getonboard(GOB_OMNIX),
        ],
    )
    monkeypatch.setattr(
        app.job_sources,
        "fetch_himalayas",
        lambda profile: [
            parse_himalayas(OOWLISH_FULLSTACK),
            parse_himalayas(OOWLISH_DATA),
            parse_himalayas(GALAXIES_ACTIVATION),
            parse_himalayas(MICRO1_FDE),
        ],
    )

    found = search_jobs(PROFILE)
    links = [job["link"] for job in found]
    assert "https://himalayas.app/companies/oowlish-technology/jobs/senior-forward-deployed-engineer-full-stack-ai" in links
    assert "https://himalayas.app/companies/oowlish-technology/jobs/senior-forward-deployed-engineer-data-engineering-ai" in links
    assert "https://www.getonbrd.com/jobs/forward-deployed-engineer-diverse-programmers-remote" in links
    assert "https://himalayas.app/companies/galaxies-labs/jobs/senior-forward-deployed-engineer-activation" in links
    assert "https://www.getonbrd.com/jobs/senior-forward-deployed-ai-engineer-gemini-enterprise-artefact-us-remote" not in links
    assert "https://www.getonbrd.com/jobs/senior-deployed-ai-engineer-anthropic-artefact-us-remote" not in links
    assert GOB_OMNIX["links"]["public_url"] not in links
    assert "https://himalayas.app/companies/micro1/jobs/forward-deployed-engineer" not in links
    assert len(found) == 4


WWR_CLOVER_USA_XML = """
<item>
  <title>Clover Health: Senior Software Engineer, Agentic AI</title>
  <region>Anywhere in the World</region>
  <category>Full-Stack Programming</category>
  <guid>https://weworkremotely.com/remote-jobs/clover-health-senior-software-engineer-agentic-ai</guid>
  <link>https://weworkremotely.com/remote-jobs/clover-health-senior-software-engineer-agentic-ai?utm_source=rss</link>
  <description><![CDATA[<p><strong>Headquarters:</strong> Remote - USA</p><p>Build applied AI systems that retrieve relevant information, call tools, and help users complete work. Remote. Python RAG. Paid in USD.</p>]]></description>
</item>
"""
WWR_CLOVER_CANADA_XML = """
<item>
  <title>Clover Health: Senior Software Developer, Agentic AI - Canada</title>
  <region>Anywhere in the World</region>
  <category>Full-Stack Programming</category>
  <guid>https://weworkremotely.com/remote-jobs/clover-health-senior-software-developer-agentic-ai-canada</guid>
  <link>https://weworkremotely.com/remote-jobs/clover-health-senior-software-developer-agentic-ai-canada?utm_source=rss</link>
  <description><![CDATA[<p><strong>Headquarters:</strong> Remote - Canada</p><p>Build applied AI systems that retrieve relevant information, call tools, and help users complete work. Remote. Python RAG.</p>]]></description>
</item>
"""
WWR_CLOVER_USA_PAGE = """
<html><body>
<p>Region Anywhere in the World</p>
<script type="application/ld+json">
{
  "@type": "JobPosting",
  "title": "Senior Software Engineer, Agentic AI",
  "hiringOrganization": {"@type": "Organization", "name": "Clover Health", "address": "Remote - USA"},
  "applicantLocationRequirements": [{"@type": "Country", "name": "BR"}, {"@type": "Country", "name": "US"}],
  "description": "Build applied AI systems. Remote. Python RAG."
}
</script>
<a href="https://job-boards.greenhouse.io/cloverhealth/jobs/8395037">Apply</a>
</body></html>
"""
WWR_CLOVER_CANADA_PAGE = """
<html><body>
<p>Region Anywhere in the World</p>
<script type="application/ld+json">
{
  "@type": "JobPosting",
  "title": "Senior Software Developer, Agentic AI - Canada",
  "hiringOrganization": {"@type": "Organization", "name": "Clover Health", "address": "Remote - Canada"},
  "description": "Build applied AI systems. Remote. Python RAG."
}
</script>
<a href="https://job-boards.greenhouse.io/cloverhealth/jobs/8399109">Apply</a>
</body></html>
"""
WWR_WORLDWIDE_OFFICIAL_PAGE = """
<html><body>
<p>Region Anywhere in the World</p>
<script type="application/ld+json">
{"@type": "JobPosting", "title": "AI Engineer",
 "hiringOrganization": {"@type": "Organization", "name": "Northwind", "address": "Remote"},
 "description": "Remote worldwide AI Engineer. Python RAG."}
</script>
<a href="https://job-boards.greenhouse.io/northwind/jobs/4242">Apply</a>
</body></html>
"""
GALAXIES_MEDIA = {
    "title": "Senior Forward Deployed Engineer · Media Integrations",
    "companyName": "Galaxies Labs",
    "locationRestrictions": ["Brazil"],
    "description": (
        "<p>Senior Forward Deployed Engineer. Python APIs SQL. Contrato PJ, 100% remoto, "
        "com o time espalhado pelo Brasil. Encontros presenciais do time em São Paulo, "
        "a princípio duas vezes por ano. Google Ads Meta Ads.</p>"
    ),
    "applicationLink": "https://himalayas.app/companies/galaxies-labs/jobs/senior-forward-deployed-engineer-media-integrations",
    "guid": "https://himalayas.app/companies/galaxies-labs/jobs/senior-forward-deployed-engineer-media-integrations",
}
DATABRICKS_FDE = {
    "title": "Associate Forward Deployed Engineer (FDE)",
    "companyName": "Databricks",
    "locationRestrictions": ["Brazil"],
    "description": (
        "<p>Associate Forward Deployed Engineer. Remote - Brazil. 2+ years of experience. "
        "Python JavaScript. You must have working rights in one of these countries to apply. Brazil</p>"
    ),
    "applicationLink": "https://himalayas.app/companies/databricks/jobs/associate-forward-deployed-engineer-fde",
    "guid": "https://himalayas.app/companies/databricks/jobs/associate-forward-deployed-engineer-fde",
}


def test_clover_wwr_listings_locked_to_usa_or_canada_are_dropped():
    usa = parse_wwr_item(_xml_item(WWR_CLOVER_USA_XML))
    canada = parse_wwr_item(_xml_item(WWR_CLOVER_CANADA_XML))
    worldwide = parse_wwr_item(_xml_item(WWR_WORLDWIDE_XML))

    assert usa is not None
    assert canada is not None
    assert usa["location"] == "Anywhere in the World"
    assert canada["location"] == "Anywhere in the World"
    assert "remote - usa" in usa.get("area", "").casefold()
    assert "remote - canada" in canada.get("area", "").casefold()
    assert canada["title"].endswith("- Canada")
    assert not fits_region(usa)
    assert not fits_region(canada)
    assert not is_match(usa, PROFILE)
    assert not is_match(canada, PROFILE)
    assert is_match(worldwide, PROFILE)


def test_wwr_html_json_ld_lock_drops_when_rss_omits_headquarters(monkeypatch):
    listing = parse_wwr_item(
        _xml_item(
            """
<item>
  <title>Clover Health: Senior Software Engineer, Agentic AI</title>
  <region>Anywhere in the World</region>
  <guid>https://weworkremotely.com/remote-jobs/clover-health-senior-software-engineer-agentic-ai</guid>
  <description>Build applied AI systems. Remote worldwide. Python RAG. Paid in USD.</description>
</item>
"""
        )
    )
    assert listing is not None
    assert listing["location"] == "Anywhere in the World"
    assert fits_region(listing)

    monkeypatch.setattr(app.job_sources, "enrich_official", enrich_official)
    monkeypatch.setattr(app.job_sources, "_read_wwr_page", lambda url: WWR_CLOVER_USA_PAGE)
    monkeypatch.setattr(
        app.job_sources,
        "_json",
        lambda url: {
            "absolute_url": "https://job-boards.greenhouse.io/cloverhealth/jobs/8395037",
            "content": "<p>Official remote Senior Software Engineer, Agentic AI. Applied AI. Python RAG. $176,900 USD.</p>",
            "location": {"name": "Remote - USA"},
        },
    )

    job = enrich_official(listing)
    assert "greenhouse.io/cloverhealth/jobs/8395037" in job["link"]
    assert job.get("location") == "Remote - USA" or "remote - usa" in job.get("requirements", "").casefold()
    assert not fits_region(job)
    assert not is_match(job, PROFILE)


def test_wwr_follows_official_canada_posting_when_rss_stays_on_weworkremotely(monkeypatch):
    listing = parse_wwr_item(_xml_item(WWR_CLOVER_CANADA_XML))
    monkeypatch.setattr(app.job_sources, "enrich_official", enrich_official)
    monkeypatch.setattr(app.job_sources, "_read_wwr_page", lambda url: WWR_CLOVER_CANADA_PAGE)
    monkeypatch.setattr(
        app.job_sources,
        "_json",
        lambda url: {
            "absolute_url": "https://job-boards.greenhouse.io/cloverhealth/jobs/8399109",
            "content": "<p>Official remote Senior Software Developer, Agentic AI. Applied AI. Python RAG.</p>",
            "location": {"name": "Remote - Canada"},
        },
    )

    job = enrich_official(listing)
    assert job["link"] == "https://job-boards.greenhouse.io/cloverhealth/jobs/8399109"
    assert job.get("location") == "Remote - Canada"
    assert not fits_region(job)
    assert not is_match(job, PROFILE)


def test_true_worldwide_wwr_role_stays_when_official_posting_is_latam_or_brazil(monkeypatch):
    listing = parse_wwr_item(_xml_item(WWR_WORLDWIDE_XML))
    monkeypatch.setattr(app.job_sources, "enrich_official", enrich_official)
    monkeypatch.setattr(app.job_sources, "_read_wwr_page", lambda url: WWR_WORLDWIDE_OFFICIAL_PAGE)

    def fake_json(url):
        return {
            "absolute_url": "https://job-boards.greenhouse.io/northwind/jobs/4242",
            "content": "<p>Official remote LATAM AI Engineer. Paid in USD. Python RAG.</p>",
            "location": {"name": "LATAM Remote"},
        }

    monkeypatch.setattr(app.job_sources, "_json", fake_json)
    latam = enrich_official(listing)
    assert latam["location"] == "LATAM Remote"
    assert fits_region(latam)
    assert is_match(latam, PROFILE)

    def brazil_json(url):
        return {
            "absolute_url": "https://job-boards.greenhouse.io/northwind/jobs/4242",
            "content": "<p>Official remote AI Engineer. Remote - Brazil. Paid in USD. Python RAG.</p>",
            "location": {"name": "Remote - Brazil"},
        }

    monkeypatch.setattr(app.job_sources, "_json", brazil_json)
    brazil = enrich_official(listing)
    assert brazil["location"] == "Remote - Brazil"
    assert fits_region(brazil)
    assert is_match(brazil, PROFILE)


def test_keep_listings_he_can_apply_to_from_recife_after_wwr_lock_filter():
    oowlish_full = parse_himalayas(OOWLISH_FULLSTACK)
    oowlish_data = parse_himalayas(OOWLISH_DATA)
    galaxies = parse_himalayas(GALAXIES_ACTIVATION)
    media = parse_himalayas(GALAXIES_MEDIA)
    databricks = parse_himalayas(DATABRICKS_FDE)
    for job in (oowlish_full, oowlish_data, galaxies, media, databricks):
        assert fits_region(job)
        assert is_match(job, PROFILE)
    assert "remote - brazil" in databricks["description"].casefold()
    assert "100% remoto" in media["description"].casefold()


def test_search_drops_clover_wwr_locks_and_keeps_applyable_roles(adzuna, monkeypatch):
    monkeypatch.setattr(app.jobs, "_adzuna", lambda country, what: [])
    monkeypatch.setattr(app.jobs, "_read_page", _unavailable_posting)
    monkeypatch.setattr(
        app.job_sources,
        "fetch_wwr",
        lambda profile: [
            parse_wwr_item(_xml_item(WWR_CLOVER_USA_XML)),
            parse_wwr_item(_xml_item(WWR_CLOVER_CANADA_XML)),
            parse_wwr_item(_xml_item(WWR_WORLDWIDE_XML)),
        ],
    )
    monkeypatch.setattr(
        app.job_sources,
        "fetch_himalayas",
        lambda profile: [
            parse_himalayas(OOWLISH_FULLSTACK),
            parse_himalayas(OOWLISH_DATA),
            parse_himalayas(GALAXIES_ACTIVATION),
            parse_himalayas(GALAXIES_MEDIA),
            parse_himalayas(DATABRICKS_FDE),
            parse_himalayas(MICRO1_FDE),
        ],
    )

    found = search_jobs(PROFILE)
    links = [job["link"] for job in found]
    titles = [job["title"] for job in found]
    assert "Senior Software Engineer, Agentic AI" not in titles
    assert "Senior Software Developer, Agentic AI - Canada" not in titles
    assert "https://weworkremotely.com/remote-jobs/clover-health-senior-software-engineer-agentic-ai" not in links
    assert "https://weworkremotely.com/remote-jobs/clover-health-senior-software-developer-agentic-ai-canada" not in links
    assert "https://weworkremotely.com/remote-jobs/northwind-ai-engineer" in links
    assert "https://himalayas.app/companies/oowlish-technology/jobs/senior-forward-deployed-engineer-full-stack-ai" in links
    assert "https://himalayas.app/companies/oowlish-technology/jobs/senior-forward-deployed-engineer-data-engineering-ai" in links
    assert "https://himalayas.app/companies/galaxies-labs/jobs/senior-forward-deployed-engineer-activation" in links
    assert "https://himalayas.app/companies/galaxies-labs/jobs/senior-forward-deployed-engineer-media-integrations" in links
    assert "https://himalayas.app/companies/databricks/jobs/associate-forward-deployed-engineer-fde" in links
    assert "https://himalayas.app/companies/micro1/jobs/forward-deployed-engineer" not in links

