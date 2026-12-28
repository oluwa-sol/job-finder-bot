import json
#!/usr/bin/env python3
"""
Job Finder Bot - Damilola Akinbobola
Fetches fresh AI/automation jobs every run, scores with Claude, sends email digest.
Run every 4-6 hours via Windows Task Scheduler.
"""

import os, json, time, hashlib, smtplib, re, feedparser, requests
from bs4 import BeautifulSoup
from anthropic import Anthropic
from datetime import datetime, timezone, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from dotenv import load_dotenv
from email.utils import parsedate_to_datetime

load_dotenv()

# ── Config ─────────────────────────────────────────────────────────────────────

ANTHROPIC_API_KEY  = os.getenv("ANTHROPIC_API_KEY")
# Which LLM scores jobs. "openai" while the Anthropic credit is empty (Nov 2026);
# set SCORER_PROVIDER back to "anthropic" in the workflow once it is topped up.
SCORER_PROVIDER    = os.getenv("SCORER_PROVIDER", "anthropic").lower()
OPENAI_API_KEY     = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL       = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")
GMAIL_USER         = os.getenv("GMAIL_USER")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD")
RECIPIENT_EMAIL    = os.getenv("RECIPIENT_EMAIL", "kelvinjr995@gmail.com")

import visa_digest

BOT_DIR      = Path(__file__).parent
SEEN_FILE    = BOT_DIR / "seen_jobs.json"
LATEST_FILE  = BOT_DIR / "jobs_latest.json"
SOURCE_HEALTH_FILE = BOT_DIR / "source_health.json"

SEARCH_KEYWORDS = [
    # Core profile titles
    "AI Automation Engineer",
    "LLM Engineer",
    "AI Automation Consultant",
    "Agentic Systems Engineer",
    "Workflow Automation Engineer",
    "AI Automation Specialist",
    "AI Automation Builder",
    "AI Automation Expert",
    "Lead AI Automation & Operations",
    "AI Engineer n8n",
    "LangChain Engineer",
    "AI Agent Developer",
    # AI solutions / implementation angle
    "AI Solutions Engineer",
    "AI Integration Engineer",
    "AI Implementation Specialist",
    "AI Enablement Consultant",
    "AI Tools Specialist",
    "AI Platform Engineer",
    "AI Workflow Specialist",
    "Agentic AI Engineer",
    "AI Product Engineer",
    "Generative AI Engineer",
    "MCP Developer",
    # Business process / operations angle
    "Business Process Automation",
    "Intelligent Process Automation",
    "Intelligent Automation Engineer",
    "Hyperautomation Engineer",
    "Digital Process Automation",
    "Process Automation Consultant",
    "Automation Architect",
    # Low-code / no-code angle
    "Low Code AI Developer",
    "No Code Automation Developer",
    "n8n Developer",
    "GoHighLevel Automation",
    "GoHighLevel Developer",
    # Broader operational AI
    "AI Operations Engineer",
    "Conversational AI Engineer",
    "Prompt Engineer",
    "AI Tooling Engineer",
    # Ops + finance niche (added 22 Dec 2026, target_roles.md)
    "RevOps Automation Engineer",
    "Revenue Operations Engineer",
    "Business Systems Engineer",
    "Business Systems Analyst Automation",
    "Finance Automation Engineer",
    "Finance Systems Engineer",
    "Accounting Automation",
    "Operations Automation Engineer",
    "Internal Tools Engineer",
]

PROFILE_SUMMARY = """
Name: Damilola Akinbobola
Title: AI Automation Builder / Engineer
Experience: Nov 2023 - Present (independent, client work)
Core skills: Multi-agent system design, LLM orchestration, n8n, Claude API, OpenAI GPT-4,
LangChain, RAG pipelines, retrieval-augmented generation, agentic task orchestration,
hallucination detection, human-in-the-loop checkpoints, output validation, model evaluation.
Tools: n8n, Make, Zapier, JavaScript, Node.js, Python, REST APIs, webhooks, JSON transformation,
Airtable, PostgreSQL, Google Sheets, ElevenLabs, Vapi, WhatsApp Business API, HubSpot, GoHighLevel.
Projects shipped:
- Multi-agent sales intelligence system (Claude API, Fathom, Instagram/Facebook/Slack) - lead scoring 1-100 in real time
- 5-agent real estate lead management system - response time hours to seconds, 24/7
- LLM content generation + auto-publishing pipeline - eliminated 8hr/week manual work
- Event-driven payment automation - payment time hours to under 90 seconds
Client coaching: Live walkthroughs, non-technical stakeholder training, documentation.
Education: B.Sc. Mechanical Engineering, FUTO 2021.
Remote, UTC+1, open to full-time and contract.
"""

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

if SCORER_PROVIDER == "openai":
    from openai import OpenAI
    client = OpenAI(api_key=OPENAI_API_KEY)
else:
    client = Anthropic(api_key=ANTHROPIC_API_KEY)


def complete_json(prompt: str) -> str:
    """Send the scoring prompt to the configured provider and return raw JSON-ish text."""
    if SCORER_PROVIDER == "openai":
        # GPT-5 models reject a custom temperature, so it is left at the default.
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
        )
        return response.choices[0].message.content or ""
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=200,
        messages=[
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": "{"},
        ]
    )
    return "{" + response.content[0].text.strip()


# ── Seen Jobs (dedup) ──────────────────────────────────────────────────────────

def load_seen() -> set:
    if not SEEN_FILE.exists():
        return set()
    try:
        data = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
        # Support both old format (list) and new format (dict with timestamps)
        if isinstance(data, list):
            return set(data)
        cutoff = (datetime.now(timezone.utc) - timedelta(days=SEEN_DAYS)).isoformat()
        return set(k for k, v in data.items() if v > cutoff)
    except Exception:
        return set()

def save_seen(seen: set, seen_ts: dict):
    now = datetime.now(timezone.utc).isoformat()
    # Keep only entries still within 7 days
    cutoff = (datetime.now(timezone.utc) - timedelta(days=SEEN_DAYS)).isoformat()
    merged = {k: v for k, v in seen_ts.items() if v > cutoff}
    for jid in seen:
        if jid not in merged:
            merged[jid] = now
    SEEN_FILE.write_text(json.dumps(merged, indent=2))

# How long a shown job stays suppressed. 7 days let still-open roles reappear
# every week, so it was raised to 60 (Nov 2026).
SEEN_DAYS = 60


def job_id(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()


def role_key(job: dict) -> str:
    """Same role reposted under a new URL (recruiters do this weekly) gets the same key."""
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
    return "role:" + hashlib.md5(f"{norm(job.get('company'))}|{norm(job.get('title'))}".encode()).hexdigest()


# ── Source: Remotive ──────────────────────────────────────────────────────────

def fetch_remotive() -> list[dict]:
    jobs = []
    try:
        r = requests.get("https://remotive.com/api/remote-jobs", timeout=15)
        data = r.json()
        for j in data.get("jobs", []):
            title = j.get("title", "")
            if not is_relevant(title):
                continue
            jobs.append({
                "title": title,
                "company": j.get("company_name", ""),
                "url": j.get("url", ""),
                "description": clean_html(j.get("description", "")),
                "location": j.get("candidate_required_location", "Remote"),
                "posted": j.get("publication_date", ""),
                "source": "Remotive",
            })
    except Exception as e:
        print(f"[Remotive] Error: {e}")
    print(f"[Remotive] {len(jobs)} relevant jobs found")
    return jobs


# ── Source: We Work Remotely ──────────────────────────────────────────────────

def fetch_wwr() -> list[dict]:
    jobs = []
    feeds = [
        "https://weworkremotely.com/categories/remote-programming-jobs.rss",
        "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
        "https://weworkremotely.com/remote-jobs.rss",
    ]
    for feed_url in feeds:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                title = entry.get("title", "")
                if not is_relevant(title):
                    continue
                jobs.append({
                    "title": title,
                    "company": entry.get("author", ""),
                    "url": entry.get("link", ""),
                    "description": clean_html(entry.get("summary", "")),
                    "location": "Remote",
                    "posted": entry.get("published", ""),
                    "source": "WeWorkRemotely",
                })
        except Exception as e:
            print(f"[WWR] Error on {feed_url}: {e}")
    print(f"[WeWorkRemotely] {len(jobs)} relevant jobs found")
    return jobs


# ── Source: Remote OK ────────────────────────────────────────────────────────

def fetch_remoteok() -> list[dict]:
    jobs = []
    try:
        # A bare "Mozilla/5.0" UA gets the connection reset by RemoteOK. The
        # full browser UA in HEADERS returns 200 with the complete feed.
        r = requests.get("https://remoteok.com/api", headers=HEADERS, timeout=15)
        data = r.json()
        for j in data:
            if not isinstance(j, dict) or "position" not in j:
                continue
            title = j.get("position", "")
            if not is_relevant(title):
                continue
            jobs.append({
                "title": title,
                "company": j.get("company", ""),
                "url": j.get("url", ""),
                "description": clean_html(j.get("description", "")),
                "location": j.get("location", "Remote") or "Remote",
                "posted": j.get("date", ""),
                "source": "RemoteOK",
            })
    except Exception as e:
        print(f"[RemoteOK] Error: {e}")
    print(f"[RemoteOK] {len(jobs)} relevant jobs found")
    return jobs


# ── Source: Arbeitnow ─────────────────────────────────────────────────────────

def fetch_arbeitnow() -> list[dict]:
    jobs = []
    try:
        r = requests.get("https://www.arbeitnow.com/api/job-board-api", timeout=15)
        data = r.json()
        for j in data.get("data", []):
            title = j.get("title", "")
            if not is_relevant(title):
                continue
            desc = clean_html(j.get("description", ""))
            # On-site German roles are kept only when they offer sponsorship,
            # since those are a relocation route rather than a location block.
            sponsored = offers_sponsorship(desc)
            if not j.get("remote", False) and not sponsored:
                continue
            if not is_english(desc):
                continue
            if not sponsored and is_geo_restricted(desc):
                continue
            jobs.append({
                "title": title,
                "company": j.get("company_name", ""),
                "url": j.get("url", ""),
                "description": desc,
                "location": "Remote" if j.get("remote") else (j.get("location") or "Germany"),
                "posted": j.get("created_at", ""),
                "source": "Arbeitnow",
            })
    except Exception as e:
        print(f"[Arbeitnow] Error: {e}")
    print(f"[Arbeitnow] {len(jobs)} relevant jobs found")
    return jobs


# ── Source: Jobicy ────────────────────────────────────────────────────────────

def fetch_jobicy() -> list[dict]:
    jobs = []
    seen_urls: set = set()
    tags = ["developer", "ai", "machine-learning", "backend"]
    for tag in tags:
        try:
            r = requests.get(f"https://jobicy.com/api/v2/remote-jobs?count=50&tag={tag}", timeout=15)
            data = r.json()
            for j in data.get("jobs", []):
                title = j.get("jobTitle", "")
                url = j.get("url", "")
                if not is_relevant(title) or url in seen_urls:
                    continue
                seen_urls.add(url)
                jobs.append({
                    "title": title,
                    "company": j.get("companyName", ""),
                    "url": url,
                    "description": clean_html(j.get("jobDescription", "")),
                    "location": j.get("jobGeo", "Remote") or "Remote",
                    "posted": j.get("pubDate", ""),
                    "source": "Jobicy",
                })
            time.sleep(1)
        except Exception as e:
            print(f"[Jobicy] Error for tag '{tag}': {e}")
    print(f"[Jobicy] {len(jobs)} relevant jobs found")
    return jobs


# ── Source: Himalayas ─────────────────────────────────────────────────────────

def fetch_himalayas() -> list[dict]:
    """
    Himalayas job pages now return 403 to scrapers, so the previous approach of
    fetching each page for its description dropped every job as "no-description"
    and the source silently went to zero in Aug 2026.

    The RSS feed already carries what we need: the full description in the
    `content` field, plus structured locationRestriction and timezoneRestriction
    fields that are far more reliable than inferring geography from prose.
    """
    jobs = []
    try:
        feed = feedparser.parse("https://himalayas.app/jobs/rss")
        for entry in feed.entries:
            title = entry.get("title", "")
            if not is_relevant(title):
                continue

            # Full HTML description lives in content[0].value; summary is a stub
            body = ""
            content = entry.get("content") or []
            if content:
                body = clean_html(content[0].get("value", ""))
            if not body:
                body = clean_html(entry.get("summary", ""))

            # Structured restriction fields, appended so classify_remote sees them
            loc_r = (entry.get("himalayasjobs_locationrestriction") or "").strip()
            tz_r  = (entry.get("himalayasjobs_timezonerestriction") or "").strip()
            if loc_r:
                body += f"\nLocation restriction: {loc_r}"
            if tz_r:
                body += f"\nTimezone restriction: {tz_r}"

            jobs.append({
                "title": title,
                "company": entry.get("himalayasjobs_companyname", "") or entry.get("author", ""),
                "url": entry.get("link", ""),
                "description": body[:4000],
                "location": loc_r or "Remote",
                "posted": entry.get("published", ""),
                "source": "Himalayas",
            })
    except Exception as e:
        print(f"[Himalayas] RSS error: {e}")

    # Filter: drop if no description, geo-restricted, or hybrid/onsite
    clean = []
    for j in jobs:
        desc = j["description"]
        if not desc:
            print(f"  [DROP no-description] {j['title']}")
            continue
        if is_hybrid_or_onsite(desc):
            print(f"  [DROP hybrid/onsite] {j['title']}")
            continue
        if is_geo_restricted(desc):
            print(f"  [DROP geo-restricted] {j['title']}")
            continue
        clean.append(j)
    print(f"[Himalayas] {len(clean)} jobs after remote/geo filter")
    return clean


# ── Source: Working Nomads ────────────────────────────────────────────────────

def fetch_landed() -> list[dict]:
    """Landed.jobs lists remote roles open to applicants in Nigeria (Nigeria-named,
    EMEA and worldwide). Reads the schema.org ItemList on the listing pages only:
    robots.txt disallows the /j/ job pages."""
    jobs, seen_urls = [], set()
    for path in ["/remote-jobs/nigeria/ai", "/remote-jobs/nigeria/software-engineer",
                 "/remote-jobs/nigeria/data-engineer", "/remote-jobs/nigeria"]:
        try:
            r = requests.get("https://www.landed.jobs" + path, headers=HEADERS, timeout=20)
            if r.status_code != 200:
                print(f"[Landed] Status {r.status_code} for {path}")
                continue
            soup = BeautifulSoup(r.text, "lxml")
            for sc in soup.find_all("script", type="application/ld+json"):
                try:
                    data = json.loads(sc.string or "")
                except Exception:
                    continue
                for d in (data if isinstance(data, list) else [data]):
                    if d.get("@type") != "ItemList":
                        continue
                    for e in d.get("itemListElement", []):
                        url, name = e.get("url", ""), e.get("name", "")
                        if not url or url in seen_urls or " at " not in name:
                            continue
                        title, company = name.rsplit(" at ", 1)
                        seen_urls.add(url)
                        if not is_relevant(title):
                            continue
                        jobs.append({
                            "title": title.strip(),
                            "company": company.strip(),
                            "url": url,
                            "description": f"{title} at {company}. Remote role listed by "
                                           "Landed as open to applicants in Nigeria.",
                            "location": "Nigeria-eligible",
                            "posted": "",
                            "source": "Landed",
                        })
            time.sleep(2)
        except Exception as e:
            print(f"[Landed] Error for {path}: {e}")
    print(f"[Landed] {len(jobs)} relevant jobs found")
    return jobs


def fetch_workingnomads() -> list[dict]:
    """
    The /feed?category=... RSS endpoints started returning 404 (checked Aug 2026).
    The JSON API still serves the full board and carries a real location field,
    which is more useful than the RSS ever was.
    """
    jobs = []
    try:
        r = requests.get("https://www.workingnomads.com/api/exposed_jobs/",
                         headers=HEADERS, timeout=20)
        if r.status_code != 200:
            print(f"[WorkingNomads] HTTP {r.status_code}")
            return jobs
        for j in r.json():
            title = j.get("title", "")
            if not is_relevant(title):
                continue
            jobs.append({
                "title": title,
                "company": j.get("company_name", ""),
                "url": j.get("url", ""),
                "description": clean_html(j.get("description", "")),
                "location": j.get("location", "Remote") or "Remote",
                "posted": j.get("pub_date", ""),
                "source": "WorkingNomads",
            })
    except Exception as e:
        print(f"[WorkingNomads] Error: {e}")
    print(f"[WorkingNomads] {len(jobs)} relevant jobs found")
    return jobs


# ── Source: Remote.co ─────────────────────────────────────────────────────────

def fetch_remoteco() -> list[dict]:
    jobs = []
    feeds = [
        "https://remote.co/remote-jobs/developer/feed/",
        "https://remote.co/remote-jobs/all/feed/",
    ]
    for feed_url in feeds:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                title = entry.get("title", "")
                if not is_relevant(title):
                    continue
                jobs.append({
                    "title": title,
                    "company": entry.get("author", ""),
                    "url": entry.get("link", ""),
                    "description": clean_html(entry.get("summary", "")),
                    "location": "Remote",
                    "posted": entry.get("published", ""),
                    "source": "RemoteCo",
                })
        except Exception as e:
            print(f"[RemoteCo] Error on {feed_url}: {e}")
    print(f"[RemoteCo] {len(jobs)} relevant jobs found")
    return jobs


# ── Source: Jobspresso ────────────────────────────────────────────────────────

def fetch_jobspresso() -> list[dict]:
    jobs = []
    try:
        feed = feedparser.parse("https://jobspresso.co/feed/")
        for entry in feed.entries:
            title = entry.get("title", "")
            if not is_relevant(title):
                continue
            jobs.append({
                "title": title,
                "company": entry.get("author", ""),
                "url": entry.get("link", ""),
                "description": clean_html(entry.get("summary", "")),
                "location": "Remote",
                "posted": entry.get("published", ""),
                "source": "Jobspresso",
            })
    except Exception as e:
        print(f"[Jobspresso] Error: {e}")
    print(f"[Jobspresso] {len(jobs)} relevant jobs found")
    return jobs


# ── Source: AIJobs.net ───────────────────────────────────────────────────────

def fetch_aijobs() -> list[dict]:
    jobs = []
    try:
        feed = feedparser.parse("https://aijobs.net/feed/")
        for entry in feed.entries:
            title = entry.get("title", "")
            if not is_relevant(title):
                continue
            jobs.append({
                "title": title,
                "company": entry.get("author", ""),
                "url": entry.get("link", ""),
                "description": clean_html(entry.get("summary", "")),
                "location": "Remote",
                "posted": entry.get("published", ""),
                "source": "AIJobs",
            })
    except Exception as e:
        print(f"[AIJobs] Error: {e}")
    print(f"[AIJobs] {len(jobs)} relevant jobs found")
    return jobs


# ── Source: Wellfound ─────────────────────────────────────────────────────────

def fetch_wellfound() -> list[dict]:
    jobs = []
    try:
        r = requests.get(
            "https://wellfound.com/jobs.json?remote=true&role=engineer",
            headers=HEADERS,
            timeout=15,
        )
        if r.status_code == 200:
            data = r.json()
            for j in (data if isinstance(data, list) else data.get("jobs", [])):
                title = j.get("title", "") or j.get("role", "")
                if not is_relevant(title):
                    continue
                jobs.append({
                    "title": title,
                    "company": j.get("startup", {}).get("name", "") if isinstance(j.get("startup"), dict) else j.get("company", ""),
                    "url": j.get("url", "") or j.get("job_url", ""),
                    "description": clean_html(j.get("description", "")),
                    "location": "Remote",
                    "posted": j.get("created_at", ""),
                    "source": "Wellfound",
                })
    except Exception as e:
        print(f"[Wellfound] Error: {e}")
    print(f"[Wellfound] {len(jobs)} relevant jobs found")
    return jobs


# ── Source: Indeed RSS ────────────────────────────────────────────────────────

def fetch_indeed() -> list[dict]:
    jobs = []
    queries = [
        "AI+Automation+Engineer",
        "LLM+Engineer",
        "AI+Agent+Developer",
        "Agentic+AI+Engineer",
        "n8n+automation",
        "AI+Workflow+Automation",
        "AI+Solutions+Engineer",
        "Prompt+Engineer+AI",
        "Make+Integromat+automation",
        "AI+Implementation+Specialist",
    ]
    for q in queries:
        try:
            url = f"https://www.indeed.com/rss?q={q}&l=remote&sort=date&fromage=1"
            feed = feedparser.parse(url)
            for entry in feed.entries:
                title = entry.get("title", "")
                jobs.append({
                    "title": title,
                    "company": entry.get("author", ""),
                    "url": entry.get("link", ""),
                    "description": clean_html(entry.get("summary", "")),
                    "location": "Remote",
                    "posted": entry.get("published", ""),
                    "source": "Indeed",
                })
            time.sleep(1)
        except Exception as e:
            print(f"[Indeed] Error for query {q}: {e}")
    print(f"[Indeed] {len(jobs)} jobs found")
    return jobs


# ── Source: LinkedIn (guest search) ──────────────────────────────────────────

def run_slot() -> int:
    """0, 1 or 2, changing every 3 hours (UTC), so consecutive runs share the LinkedIn load."""
    return (datetime.now(timezone.utc).hour // 3) % 3


def fetch_linkedin() -> list[dict]:
    jobs = []
    keywords_to_try = [
        "AI Automation Engineer",
        "LLM Engineer",
        "AI Agent Developer",
        "Agentic AI Engineer",
        "n8n automation",
        "AI Automation Consultant",
        "AI Solutions Engineer",
        "AI Workflow Automation",
        "Make Zapier automation",
        "Prompt Engineer",
        "AI Implementation Specialist",
        "AI Product Engineer",
        "Generative AI Engineer",
        "GoHighLevel Automation",
        "AI Workflow Engineer",
        "AI Engineer",
        "Applied AI Engineer",
        "AI Agent Engineer",
        "Forward Deployed Engineer AI",
        "AI Operations",
        "Automation Engineer",
        "GTM Engineer",
        "Claude Code",
        # Ops + finance niche (22 Dec 2026)
        "AI Operations Engineer",
        "RevOps Automation",
        "Business Systems Engineer",
        "Finance Automation",
        "Operations Automation Engineer",
        "Internal Tools Engineer",
    ]
    # Nigeria alone returned 1-3 jobs a day. Worldwide and EMEA searches add the
    # global-remote roles; the real-location check later drops country-locked ones.
    # Window is 3 days: seen_jobs dedupes, so nothing repeats.
    scopes = ["location=Nigeria", "geoId=92000000", "geoId=91000007"]
    # Wider scopes only use the core titles, or LinkedIn rate-limits the run
    # (69 searches took 29 minutes on 4 Dec). Hard time budget as a backstop.
    core = ["AI Automation Engineer", "AI Agent Developer", "n8n automation",
            "AI Solutions Engineer", "AI Workflow Automation", "Applied AI Engineer",
            "AI Implementation Specialist", "Forward Deployed Engineer AI"]
    searches = [(k, scopes[0]) for k in keywords_to_try] +                [(k, sc) for sc in scopes[1:] for k in core]
    # Run a third of the searches each run (rotates every 3 hours), so LinkedIn
    # sees ~13 requests per run instead of ~39. 429s were blocking most searches.
    slot = run_slot()
    searches = searches[slot::3]
    print(f"[LinkedIn] Rotation slot {slot}: {len(searches)} searches this run")
    t_start = time.time()
    blocked = 0  # consecutive 429s: LinkedIn wants a longer pause, not more requests
    for keyword, scope in searches:
        if time.time() - t_start > 600:
            print("[LinkedIn] Search time budget used up, stopping searches")
            break
        try:
            encoded = keyword.replace(" ", "%20")
            url = (
                f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
                f"?keywords={encoded}&{scope}&f_TPR=r259200&f_WT=2&start=0"
            )
            r = requests.get(url, headers=HEADERS, timeout=15)
            if r.status_code == 429:  # rate limited: wait and try once more
                time.sleep(25)
                r = requests.get(url, headers=HEADERS, timeout=15)
            if r.status_code != 200:
                print(f"[LinkedIn] Status {r.status_code} for '{keyword}' ({scope})")
                blocked = blocked + 1 if r.status_code == 429 else 0
                if blocked >= 3:  # three in a row: cool down before the next search
                    print("[LinkedIn] Rate limited 3x in a row, cooling down 90s")
                    time.sleep(90)
                    blocked = 0
                else:
                    time.sleep(3)
                continue
            blocked = 0
            soup = BeautifulSoup(r.text, "lxml")
            cards = soup.find_all("li")
            for card in cards:
                title_el = card.find("h3", class_="base-search-card__title")
                company_el = card.find("h4", class_="base-search-card__subtitle")
                link_el = card.find("a", class_="base-card__full-link")
                if not title_el or not link_el:
                    continue
                title = title_el.get_text(strip=True)
                if not is_relevant(title):
                    continue
                company = company_el.get_text(strip=True) if company_el else ""
                link = link_el.get("href", "")
                # Normalize to canonical www.linkedin.com URL using just the numeric job ID
                clean_link = link.split("?")[0]
                id_match = re.search(r"-(\d{10,})$", clean_link)
                canonical = f"https://www.linkedin.com/jobs/view/{id_match.group(1)}" if id_match else clean_link
                jobs.append({
                    "title": title,
                    "company": company,
                    "url": canonical,
                    "description": "",
                    "location": "Remote",
                    "posted": "",
                    "source": "LinkedIn",
                })
            time.sleep(10)
        except Exception as e:
            print(f"[LinkedIn] Error for '{keyword}': {e}")
            time.sleep(3)
    # Dedupe across keywords and skip jobs already seen, so the description
    # budget is spent on new jobs only (it used to go on repeats).
    seen = load_seen()
    uniq, urls = [], set()
    for j in jobs:
        if j["url"] in urls or job_id(j["url"]) in seen or role_key(j) in seen:
            continue
        urls.add(j["url"]); uniq.append(j)
    jobs = uniq[:50]
    print(f"[LinkedIn] Fetching descriptions for {len(jobs)} jobs...")
    for j in jobs:
        try:
            jid_m = re.search(r"/view/(\d+)", j["url"])
            api = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{jid_m.group(1)}" if jid_m else j["url"]
            r = requests.get(api, headers=HEADERS, timeout=10)
            if r.status_code == 429:
                time.sleep(15)
                r = requests.get(api, headers=HEADERS, timeout=10)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, "lxml")
                # Real job location ("London, England, United Kingdom"). f_WT=2 remote
                # jobs are usually remote within that one country, so this matters most.
                loc_el = soup.find(class_=lambda c: c and "topcard__flavor--bullet" in c)
                if loc_el and loc_el.get_text(strip=True):
                    j["location"] = loc_el.get_text(strip=True)

                # Extract work arrangement from JSON-LD (most reliable signal)
                # jobLocationType: "TELECOMMUTE" = remote, anything else = not remote
                work_type_confirmed = None
                for script in soup.find_all("script", type="application/ld+json"):
                    try:
                        data = json.loads(script.string or "")
                        jlt = data.get("jobLocationType", "")
                        if jlt:
                            work_type_confirmed = jlt.upper()
                            break
                        # Some postings use applicantLocationRequirements instead
                        alr = data.get("applicantLocationRequirements", "")
                        if alr:
                            work_type_confirmed = "TELECOMMUTE" if "remote" in str(alr).lower() else "ONSITE"
                    except Exception:
                        pass

                # Fallback: check LinkedIn's criteria pills ("On-site", "Hybrid", "Remote")
                if work_type_confirmed is None:
                    for el in soup.find_all(class_=lambda c: c and "workplace-type" in c):
                        text = el.get_text(strip=True).lower()
                        if "remote" in text:
                            work_type_confirmed = "TELECOMMUTE"
                        elif "hybrid" in text or "on-site" in text or "onsite" in text:
                            work_type_confirmed = "ONSITE"
                        break
                    # Also check criteria items which sometimes contain the work type
                    if work_type_confirmed is None:
                        for item in soup.find_all("li", class_=lambda c: c and "description__job-criteria-item" in c):
                            header = item.find("h3")
                            value = item.find("span", class_=lambda c: c and "description__job-criteria-text--criteria" in c)
                            if header and value:
                                h = header.get_text(strip=True).lower()
                                v = value.get_text(strip=True).lower()
                                if "workplace" in h or "work type" in h or "work arrangement" in h:
                                    if "remote" in v:
                                        work_type_confirmed = "TELECOMMUTE"
                                    elif "hybrid" in v or "on-site" in v or "onsite" in v:
                                        work_type_confirmed = "ONSITE"

                j["_linkedin_work_type"] = work_type_confirmed or "UNKNOWN"

                desc_el = soup.find("div", class_="description__text") or \
                          soup.find("div", {"class": lambda c: c and "description" in c}) or \
                          soup.find("div", class_="show-more-less-html__markup")
                if desc_el:
                    j["description"] = clean_html(desc_el.get_text())
                # Try to extract the external apply URL (company ATS / careers page)
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("http") and "linkedin.com" not in href:
                        cls = " ".join(a.get("class", []))
                        tracking = a.get("data-tracking-control-name", "")
                        if "apply" in cls.lower() or "apply" in tracking.lower():
                            j["apply_url"] = href
                            break
            time.sleep(1)
        except Exception:
            pass

    # Pre-filter: drop jobs that are not confirmed remote
    confirmed_remote = []
    for j in jobs:
        wt = j.get("_linkedin_work_type", "UNKNOWN")
        desc = j.get("description", "").lower()

        # Drop if LinkedIn's own metadata says on-site or hybrid
        if wt == "ONSITE":
            print(f"  [DROP linkedin=onsite] {j['title']} at {j['company']}")
            continue

        # Drop if no description fetched (can't verify)
        if not desc:
            print(f"  [DROP no-description] {j['title']} at {j['company']}")
            continue

        # Drop if description text reveals hybrid/onsite regardless of metadata
        if is_hybrid_or_onsite(desc):
            print(f"  [DROP hybrid/onsite in desc] {j['title']} at {j['company']}")
            continue

        # Keep if LinkedIn confirmed remote, or if UNKNOWN but description passes
        if wt == "TELECOMMUTE":
            print(f"  [KEEP linkedin=remote] {j['title']} at {j['company']}")
        else:
            print(f"  [KEEP unconfirmed, no disqualifiers] {j['title']} at {j['company']}")

        confirmed_remote.append(j)

    print(f"[LinkedIn] {len(confirmed_remote)} jobs after hybrid/onsite filter")
    return confirmed_remote


# ── Source: LinkedIn (visa sponsorship, on-site allowed) ──────────────────────

# Countries with a workable sponsored-visa route from Nigeria (Nov 2026):
# NL Highly Skilled Migrant, DE Blue Card, IE Critical Skills, UK Skilled
# Worker, UAE employer visa.
SPONSOR_LOCATIONS = ["United Kingdom", "Germany", "Netherlands", "Ireland",
                     "United Arab Emirates"]
SPONSOR_KEYWORDS  = ["AI Engineer visa sponsorship",
                     "AI Automation Engineer relocation",
                     "LLM Engineer visa sponsorship",
                     "AI Solutions Engineer relocation"]

def fetch_linkedin_sponsored() -> list[dict]:
    """
    On-site or hybrid roles are fine here: the job only survives if its
    description offers visa sponsorship or relocation (offers_sponsorship).
    """
    jobs, seen_urls = [], set()
    locs = SPONSOR_LOCATIONS[run_slot()::3]  # 2 countries per run, all 6 every 9 hours
    print(f"[LinkedIn-Sponsored] This run: {', '.join(locs)}")
    for loc in locs:
        per_loc = 0
        for keyword in SPONSOR_KEYWORDS:
            if per_loc >= 8:
                break
            try:
                url = (
                    f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
                    f"?keywords={requests.utils.quote(keyword)}"
                    f"&location={requests.utils.quote(loc)}&f_TPR=r86400&start=0"
                )
                r = requests.get(url, headers=HEADERS, timeout=15)
                if r.status_code != 200:
                    print(f"[LinkedIn-Sponsored] Status {r.status_code} for '{keyword}' in {loc}")
                    time.sleep(3)
                    continue
                soup = BeautifulSoup(r.text, "lxml")
                for card in soup.find_all("li"):
                    title_el = card.find("h3", class_="base-search-card__title")
                    company_el = card.find("h4", class_="base-search-card__subtitle")
                    link_el = card.find("a", class_="base-card__full-link")
                    if not title_el or not link_el:
                        continue
                    title = title_el.get_text(strip=True)
                    if not is_relevant(title):
                        continue
                    clean_link = link_el.get("href", "").split("?")[0]
                    id_match = re.search(r"-(\d{10,})$", clean_link)
                    canonical = f"https://www.linkedin.com/jobs/view/{id_match.group(1)}" if id_match else clean_link
                    if canonical in seen_urls or per_loc >= 8:
                        continue
                    seen_urls.add(canonical)
                    per_loc += 1
                    jobs.append({
                        "title": title,
                        "company": company_el.get_text(strip=True) if company_el else "",
                        "url": canonical,
                        "description": "",
                        "location": loc,
                        "posted": "",
                        "source": "LinkedIn-Sponsored",
                    })
                time.sleep(6)
            except Exception as e:
                print(f"[LinkedIn-Sponsored] Error for '{keyword}' in {loc}: {e}")
                time.sleep(3)

    # Capped at 8 per country above so every country gets descriptions fetched
    print(f"[LinkedIn-Sponsored] Fetching descriptions for {len(jobs)} jobs...")
    kept = []
    for j in jobs:
        try:
            r = requests.get(j["url"], headers=HEADERS, timeout=8)
            if r.status_code == 429:
                time.sleep(20)
                r = requests.get(j["url"], headers=HEADERS, timeout=8)
            soup = BeautifulSoup(r.text, "lxml") if r.status_code == 200 else None
            desc_el = soup and (soup.find("div", class_="description__text") or
                                soup.find("div", class_="show-more-less-html__markup"))
            if not desc_el:
                # LinkedIn blocked the description. Don't drop it unseen: list it
                # as "sponsorship unverified" so Damilola checks it by hand.
                j["relocation_market"] = f"{j['location']} (sponsorship unverified)"
                j["desc_missing"] = True
                print(f"  [KEEP unverified, description blocked] {j['title']} at {j['company']}")
                kept.append(j)
                time.sleep(3)
                continue
            j["description"] = clean_html(desc_el.get_text())
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if href.startswith("http") and "linkedin.com" not in href:
                    tracking = a.get("data-tracking-control-name", "")
                    if "apply" in " ".join(a.get("class", [])).lower() or "apply" in tracking.lower():
                        j["apply_url"] = href
                        break
            if offers_sponsorship(j["description"]):
                print(f"  [KEEP sponsored] {j['title']} at {j['company']} ({j['location']})")
                kept.append(j)
            else:
                print(f"  [DROP no sponsorship stated] {j['title']} at {j['company']}")
            time.sleep(3)
        except Exception:
            pass
    print(f"[LinkedIn-Sponsored] {len(kept)} jobs offer sponsorship or relocation")
    return kept


# ── Source: company job boards (Greenhouse / Lever / Ashby public APIs) ───────

# Companies watched directly, because they sponsor visas or hire remotely and
# their roles rarely show up on the remote boards. Add one line per company:
#   (display name, ATS, board id)   board id = the slug in their careers URL
COMPANY_BOARDS = [
    # UK / Ireland
    ("Monzo",       "greenhouse", "monzo"),        # bank, states it sponsors visas
    ("Wise",        "greenhouse", "wise"),
    ("GoCardless",  "greenhouse", "gocardless"),
    ("Cleo",        "greenhouse", "cleo"),         # AI money assistant
    ("Deliveroo",   "greenhouse", "deliveroo"),
    ("Intercom",    "greenhouse", "intercom"),     # AI customer service (Fin)
    ("PolyAI",      "greenhouse", "polyai"),       # voice AI agents
    ("Form3",       "greenhouse", "form3"),
    ("Synthesia",   "ashby",      "synthesia"),    # AI video
    ("ElevenLabs",  "ashby",      "elevenlabs"),   # voice AI
    ("Faculty",     "ashby",      "faculty"),      # applied AI consultancy
    ("Multiverse",  "ashby",      "multiverse"),
    ("Wayve",       "ashby",      "wayve"),        # states it sponsors visas
    ("Marshmallow", "ashby",      "marshmallow"),
    ("Paddle",      "ashby",      "paddle"),
    ("TrueLayer",   "ashby",      "truelayer"),
    ("Tractable",   "ashby",      "tractable"),
    ("Spotify",     "lever",      "spotify"),
    # EU
    ("N26",         "greenhouse", "n26"),          # Germany
    ("Adyen",       "greenhouse", "adyen"),        # Netherlands
    ("Celonis",     "greenhouse", "celonis"),      # Germany, process automation
    ("DeepL",       "ashby",      "deepl"),        # Germany
    ("Mollie",      "ashby",      "mollie"),       # Netherlands
    ("Doctolib",    "ashby",      "doctolib"),     # France, health tech
    ("n8n",         "ashby",      "n8n"),          # Germany, automation
    ("Miro",        "ashby",      "miro"),
    # Germany relocation employers (Berlin offices). Finland dropped 20 Dec 2026.
    ("Wolt",        "greenhouse", "wolt"),         # Berlin
    ("Futurice",    "teamtailor", "careers.futurice.com"),  # consultancy, Berlin
    # Remote-first / global
    ("GitLab",      "greenhouse", "gitlab"),
    ("Zapier",      "ashby",      "zapier"),
    ("Stripe",      "greenhouse", "stripe"),
    ("Cohere",      "ashby",      "cohere"),
    # AI agent / automation companies, added 17 Dec 2026 (endpoints verified)
    ("Supabase",    "ashby",      "supabase"),
    ("Relevance AI","ashby",      "relevanceai"),
    ("Attio",       "ashby",      "attio"),
    ("Dust",        "ashby",      "dust"),
    ("Decagon",     "ashby",      "decagon"),
    ("LangChain",   "ashby",      "langchain"),
    ("Linear",      "ashby",      "linear"),
    ("Replit",      "ashby",      "replit"),
    ("Modal",       "ashby",      "modal"),
    ("Writer",      "ashby",      "writer"),
    ("Parloa",      "ashby",      "parloa"),
    ("Hex",         "ashby",      "hex"),
    ("Lovable",     "ashby",      "lovable"),
    ("PostHog",     "ashby",      "posthog"),
    ("Apollo.io",   "ashby",      "apollo"),
    ("Vercel",      "greenhouse", "vercel"),
    ("Grafana Labs","greenhouse", "grafanalabs"),
    ("Twilio",      "greenhouse", "twilio"),
    ("Workato",     "greenhouse", "workato"),
    ("Elastic",     "greenhouse", "elastic"),
    ("Airtable",    "greenhouse", "airtable"),
    # Verified visa sponsors in the ops/finance niche, added 20 Dec 2026
    # (UK register / Dutch IND register; UAE employers sponsor by default)
    ("Tide",        "greenhouse", "tide"),         # UK, SME banking
    ("Zopa",        "lever",      "zopa"),         # UK, bank
    ("Funding Circle","ashby",    "fundingcircle"),# UK, SME lending
    ("Thought Machine","ashby",   "thought-machine"), # UK, core banking
    ("Quantexa",    "ashby",      "quantexa"),     # UK, decision intelligence
    ("Cognism",     "greenhouse", "cognism"),      # UK, sales data ops
    ("Ocado",       "greenhouse", "ocadogroup"),   # UK, logistics automation
    ("Thoughtworks","ashby",      "thoughtworks"), # UK, consultancy
    ("Finom",       "greenhouse", "finom"),        # NL, SME banking + invoicing
    ("Flexport",    "greenhouse", "flexport"),     # NL, freight forwarding
    ("Uber Freight","greenhouse", "uberfreight"),  # NL, freight
    ("Bol.com",     "greenhouse", "bolcom"),       # NL, e-commerce ops
    ("Careem",      "greenhouse", "careem"),       # UAE
    ("Ziina",       "ashby",      "ziina"),        # UAE, payments
    ("Ankar",       "ashby",      "ankar"),        # UAE
]

# Companies confirmed as visa sponsors (UK Home Office register, 18 Dec 2026;
# Dutch IND recognised sponsors, 20 Dec 2026). Their roles in that country are
# kept even when the advert does not mention sponsorship, flagged "ask".
UK_CITIES = r"United Kingdom|\bUK\b|England|Scotland|London|Manchester|Edinburgh|Belfast|Birmingham|Leeds|Bristol|Cambridge|Newcastle|Milton Keynes|Hatfield|Harrogate|Glasgow"
NL_CITIES = r"Netherlands|Amsterdam|Rotterdam|Utrecht|Eindhoven|Delft|Groningen|The Hague|Den Haag|Breda"
UAE_CITIES = r"United Arab Emirates|\bUAE\b|Dubai|Abu Dhabi|Sharjah"
SPONSOR_VERIFIED = {
    **{n: ("UK", UK_CITIES) for n in ["Monzo", "Wise", "GoCardless", "Cleo", "Deliveroo", "Intercom", "PolyAI", "Form3",
        "Synthesia", "ElevenLabs", "Faculty", "Multiverse", "Wayve", "Marshmallow", "Paddle", "TrueLayer", "Tractable",
        "Tide", "Zopa", "Funding Circle", "Thought Machine", "Quantexa", "Cognism", "Ocado", "Thoughtworks"]},
    **{n: ("Netherlands", NL_CITIES) for n in ["Adyen", "Mollie", "Celonis", "Finom", "Flexport", "Uber Freight", "Bol.com"]},
    **{n: ("UAE", UAE_CITIES) for n in ["Careem", "Ziina", "Ankar"]},
}
# Checked Nov 2026. Only roles that offer sponsorship or are genuinely global
# survive classify_remote(), so watching more companies costs no extra scoring.

# Employers in the Germany relocation plan: their DE roles are kept
# and flagged "ask about sponsorship" even when the posting does not state it.
RELOCATION_COMPANIES = {"Wolt", "Futurice", "n8n", "Celonis", "DeepL"}


def fetch_thehub() -> list[dict]:
    """TheHub (thehub.io): Nordic startup jobs, English-first. Finland only.

    Listing pages give job ids; each job page carries title and description in
    its embedded data. Titles are filtered before descriptions are kept.
    """
    import html as _html
    ids = []
    for q in ["AI", "automation", "machine learning", "python"]:
        try:
            r = requests.get("https://thehub.io/jobs", params={"countryCode": "FI", "search": q},
                             headers=HEADERS, timeout=40)
            r.raise_for_status()
            ids += re.findall(r'href="/jobs/([a-f0-9]{24})"', r.text)
        except Exception as e:
            print(f"[TheHub] search '{q}' failed: {e}")
    ids = list(dict.fromkeys(ids))[:60]
    jobs = []
    for jid in ids:
        try:
            r = requests.get(f"https://thehub.io/jobs/{jid}", headers=HEADERS, timeout=40)
            r.raise_for_status()
            t = re.search(r'"title":"((?:[^"\\]|\\.)*)"', r.text)
            d = re.search(r'"description":"((?:[^"\\]|\\.)*)"', r.text)
            if not t:
                continue
            title = _html.unescape(json.loads('"' + t.group(1) + '"'))
            if not is_relevant(title):
                continue
            desc = json.loads('"' + d.group(1) + '"') if d else ""
            city = re.search(r"(Helsinki|Espoo|Tampere|Oulu|Turku|Vantaa)", r.text)
            jobs.append({
                "title": title, "company": (re.search(r'"name":"([^"]{1,60})"', r.text) or [None, "TheHub startup"])[1],
                "url": f"https://thehub.io/jobs/{jid}", "apply_url": f"https://thehub.io/jobs/{jid}",
                "description": clean_html(_html.unescape(desc)),
                "location": f"{city.group(1) if city else 'Finland'}, Finland",
                "posted": "", "source": "TheHub", "relocation_market": "Finland",
            })
            time.sleep(1)
        except Exception as e:
            print(f"[TheHub] job {jid} failed: {e}")
    print(f"[TheHub] {len(jobs)} AI/automation roles in Finland (from {len(ids)} listings)")
    return jobs


def fetch_hn_hiring() -> list[dict]:
    """Latest monthly 'Ask HN: Who is hiring?' thread via the public Algolia API.

    Keeps top-level posts that mention remote work and AI/LLM/automation; the
    usual geography and title filters run on them afterwards like any source.
    """
    import html as _html
    r = requests.get("https://hn.algolia.com/api/v1/search_by_date",
                     params={"tags": "story,author_whoishiring", "query": "who is hiring"}, timeout=20)
    r.raise_for_status()
    story = next(h for h in r.json()["hits"] if "who is hiring" in h["title"].lower())
    item = requests.get(f"https://hn.algolia.com/api/v1/items/{story['objectID']}", timeout=60).json()
    jobs = []
    for k in item.get("children", []):
        text = _html.unescape(re.sub(r"<p>", "\n", k.get("text") or ""))
        text = re.sub(r"<[^>]+>", " ", text).strip()
        low = text.lower()
        if "remote" not in low or not re.search(
                r"\b(llm|llms|ai agents?|agentic|automation|genai|applied ai|ai engineer|machine learning)\b", low):
            continue
        parts = [x.strip() for x in text.split("\n", 1)[0].split("|")]
        jobs.append({
            "title": parts[1] if len(parts) > 1 else parts[0][:80],
            "company": parts[0][:60],
            "url": f"https://news.ycombinator.com/item?id={k['id']}",
            "description": text[:5000],
            "location": parts[2] if len(parts) > 2 else "Remote",
            "posted": (k.get("created_at") or "")[:10],
            "source": "HN-WhoIsHiring",
        })
    print(f"[HN] {story['title']}: {len(jobs)} remote AI posts")
    return jobs


def fetch_company_boards() -> list[dict]:
    """Pull every open role from each watched company's public job board.

    Titles are filtered with is_relevant() later in the pipeline like every other
    source; sponsorship is detected from the full description by classify_remote().
    """
    import html as _html
    jobs = []
    for name, ats, board in COMPANY_BOARDS:
        try:
            if ats == "greenhouse":
                r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs",
                                 params={"content": "true"}, headers=HEADERS, timeout=30)
                r.raise_for_status()
                for j in r.json().get("jobs", []):
                    jobs.append({
                        "title": j.get("title", ""),
                        "company": name,
                        "url": j.get("absolute_url", ""),
                        "apply_url": j.get("absolute_url", ""),
                        "description": clean_html(_html.unescape(j.get("content", "") or "")),
                        "location": (j.get("location") or {}).get("name", ""),
                        "posted": (j.get("first_published") or j.get("updated_at") or "")[:10],
                        "source": f"Company-{name}",
                    })
            elif ats == "lever":
                r = requests.get(f"https://api.lever.co/v0/postings/{board}", params={"mode": "json"},
                                 headers=HEADERS, timeout=30)
                r.raise_for_status()
                for j in r.json():
                    jobs.append({
                        "title": j.get("text", ""),
                        "company": name,
                        "url": j.get("hostedUrl", ""),
                        "apply_url": j.get("applyUrl") or j.get("hostedUrl", ""),
                        "description": clean_html(j.get("descriptionPlain") or j.get("description", "") or ""),
                        "location": (j.get("categories") or {}).get("location", ""),
                        "posted": (datetime.fromtimestamp(j["createdAt"]/1000, timezone.utc).strftime("%Y-%m-%d") if j.get("createdAt") else ""),
                        "source": f"Company-{name}",
                    })
            elif ats == "ashby":
                r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{board}",
                                 params={"includeCompensation": "false"}, headers=HEADERS, timeout=30)
                r.raise_for_status()
                for j in r.json().get("jobs", []):
                    jobs.append({
                        "title": j.get("title", ""),
                        "company": name,
                        "url": j.get("jobUrl", ""),
                        "apply_url": j.get("applyUrl") or j.get("jobUrl", ""),
                        "description": clean_html(j.get("descriptionPlain") or j.get("descriptionHtml", "") or ""),
                        "location": j.get("location", ""),
                        "posted": (j.get("publishedAt") or "")[:10],
                        "source": f"Company-{name}",
                    })
            elif ats == "teamtailor":
                import xml.etree.ElementTree as ET
                r = requests.get(f"https://{board}/jobs.rss", headers=HEADERS, timeout=30)
                r.raise_for_status()
                ns = {"tt": "https://teamtailor.com/locations"}
                for it in ET.fromstring(r.content).iter("item"):
                    locs = [e.text or "" for e in it.iter() if e.tag.endswith("city") or e.tag.endswith("country")]
                    jobs.append({
                        "title": it.findtext("title", ""),
                        "company": name,
                        "url": it.findtext("link", ""),
                        "apply_url": it.findtext("link", ""),
                        "description": clean_html(_html.unescape(it.findtext("description", "") or "")),
                        "location": ", ".join(dict.fromkeys(x for x in locs if x)),
                        "posted": "",
                        "source": f"Company-{name}",
                    })
            if name in RELOCATION_COMPANIES:
                for x in jobs:
                    if x["company"] == name and re.search(r"Germany|Berlin|Munich|München|Stuttgart|Hamburg|Cologne|Köln",
                                                          x["location"], re.I):
                        x["relocation_market"] = "Germany"
            if name in SPONSOR_VERIFIED:
                market, pat = SPONSOR_VERIFIED[name]
                for x in jobs:
                    if x["company"] == name and not x.get("relocation_market") and re.search(pat, x["location"], re.I):
                        x["relocation_market"] = market
                        x["licensed_sponsor"] = True
            print(f"[Company boards] {name}: {sum(1 for x in jobs if x['company'] == name)} open roles")
        except Exception as e:
            print(f"[Company boards] {name} ({ats}) failed: {e}")
    relevant = [j for j in jobs if is_relevant(j["title"])]
    print(f"[Company boards] {len(relevant)} AI/automation roles of {len(jobs)}")
    return relevant


# ── Visa sponsorship detection ────────────────────────────────────────────────

SPONSORSHIP_SIGNALS = re.compile(
    r"\b(visa sponsorship (is )?(available|provided|offered|possible)|"
    r"(offer|offers|provide|provides|support|supports|including)\s+(full\s+)?(visa|relocation)|"
    r"sponsor (your|a|the) (visa|work permit)|we (can|will|do) sponsor|"
    r"relocation (package|support|assistance|bonus|budget)|"
    r"visa (and|&) relocation|relocation (and|&) visa|help(ing)? you relocate|"
    r"blue card|highly skilled migrant|kennismigrant|critical skills (employment )?permit)\b",
    re.IGNORECASE,
)
NO_SPONSORSHIP = re.compile(
    r"\b(no|not|unable to|cannot|can't|do not|don't|won't|will not|without)\b"
    r".{0,25}\b(sponsor|sponsorship|relocation)",
    re.IGNORECASE,
)

def offers_sponsorship(text: str) -> bool:
    """True when the posting offers visa sponsorship or relocation and never refuses it."""
    return bool(SPONSORSHIP_SIGNALS.search(text or "")) and not NO_SPONSORSHIP.search(text or "")


# ── Remote / language filters ─────────────────────────────────────────────────

HYBRID_ONSITE_PATTERNS = [
    r"\bhybrid\b", r"\bon[- ]?site\b", r"\bon[- ]?location\b",
    r"\bin[- ]?office\b", r"\boffice days\b", r"\bdays? (per|a|in the) week (in|at) (the )?office\b",
    r"\bwork from (our|the) office\b", r"\breport to (the )?(office|hq|headquarters)\b",
    r"\bcommut", r"\bpresence required\b",
]

# Geo-restriction signals: role is remote but only open to specific countries/regions
GEO_RESTRICTION_PATTERNS = [
    r"\bonly (open|available|accepting).{0,30}(us|uk|eu|canada|australia|india|latam|latin america|europe|asia)\b",
    r"\bmust be (based|located|residing).{0,20}(us|uk|eu|canada|australia|india|latam|europe|asia)\b",
    r"\bauthorized to work in\b",
    r"\bwork authorization.{0,20}(us|uk|canada|australia)\b",
    r"\b(us|uk) (citizens?|residents?|nationals?) only\b",
    r"\beligible to work in the (us|uk|eu|canada|australia)\b",
    r"\bapplicants? (must|should) (be|reside|live).{0,20}(us|uk|eu|canada|spain|uruguay|pakistan|india|latin america|latam)\b",
    r"\bthis role is (open|available) (only |exclusively )?(to|for) (candidates? in|residents? of)\b",
    r"\bno (visa )?sponsor(ship)?\b",
    r"\bcandidates? based in\b",
    r"\blocated in (the )?(us|usa|united states|uk|united kingdom|eu|europe|canada|australia|spain|uruguay|pakistan)\b",
]

def is_geo_restricted(text: str) -> bool:
    t = text.lower()
    for pat in GEO_RESTRICTION_PATTERNS:
        if re.search(pat, t, re.IGNORECASE):
            return True
    return False

# City-name signals: "Location: [City, Country]" or "📍 City"
CITY_LOCATION_PATTERN = re.compile(
    r"(?:location\s*[:\-–]\s*|📍\s*)([A-Z][a-zA-Z\s]+,\s*[A-Z][a-zA-Z\s]+)"
)

GERMAN_MARKERS = [
    "minijob", "homeoffice", "stunden", "bewerb", "arbeit", "gehalt",
    "wir bieten", "aufgaben", "qualifikation", "umfragen", "telefonist",
]

def is_hybrid_or_onsite(description: str) -> bool:
    desc = description.lower()
    for pat in HYBRID_ONSITE_PATTERNS:
        if re.search(pat, desc, re.IGNORECASE):
            return True
    # City-pattern check: "Location: Bucharest, Romania" → likely not remote
    city_match = CITY_LOCATION_PATTERN.search(description)
    if city_match:
        return True
    return False

def is_english(description: str) -> bool:
    if not description:
        return True
    desc = description.lower()
    german_hits = sum(1 for m in GERMAN_MARKERS if m in desc)
    return german_hits < 3


# ── Relevance filter ──────────────────────────────────────────────────────────

# Terms requiring exact word-boundary match (short/ambiguous substrings that cause false positives)
RELEVANT_TERMS_WORD = [
    "ai", "ml", "nlp", "rag", "llm", "gpt", "rpa",
]
# Terms safe for substring match
RELEVANT_TERMS_SUBSTR = [
    "automation", "agentic", "agent", "n8n", "langchain",
    "openai", "claude", "workflow", "machine learning",
    "artificial intelligence", "chatbot", "retrieval", "generative",
    "prompt engineer", "integration specialist", "zapier", "make.com",
    "intelligent process", "hyperautomation", "digital process",
    "low-code", "no-code", "crewai", "autogen", "vapi",
    "ai solutions", "ai platform", "ai workflow", "ai tool",
    "ai engineer", "ai specialist", "ai consultant", "ai developer",
    "ai trainer", "ai evaluator", "ai implementation",
    "gohighlevel", "ghl", "mcp", "voice ai", "ai product",
    "revops", "revenue operations", "business systems", "finance systems", "internal tools",
]

# Job titles that pass the keyword check but are completely off-profile
EXCLUDE_TITLE_TERMS = [
    # Engineering disciplines unrelated to AI
    "civil engineer", "grid engineer", "mechanical engineer", "electrical engineer",
    "structural engineer", "environmental engineer", "water engineer", "drainage",
    "permit engineer", "work permit",
    # Compliance / legal / finance
    "aml officer", "compliance officer", "chief aml", "patent agent", "patent attorney",
    # Operations / logistics
    "supply chain", "clinical", "logistics", "fundraising", "coordinator",
    # Marketing / media
    "paid media", "paid search", "seo manager", "social media manager",
    "media strategist", "media manager", "media buyer",
    # Medical
    "surgeon", "physician", "nurse", "doctor",
    # German survey / irrelevant roles
    "telefonist", "interviewer", "umfragen", "homeoffice",
    # AI-adjacent but consistently off-profile
    "safety specialist", "adversarial specialist", "privacy compliance",
    "rpa developer",  # often on-prem, mainframe-heavy
]

def is_relevant(title: str) -> bool:
    t = title.lower()
    if any(excl in t for excl in EXCLUDE_TITLE_TERMS):
        return False
    # Word-boundary check for short terms (prevents "ai" matching "paid", "ml" matching "html")
    for term in RELEVANT_TERMS_WORD:
        if re.search(rf"\b{re.escape(term)}\b", t):
            return True
    # Substring check is fine for longer, unambiguous terms
    return any(term in t for term in RELEVANT_TERMS_SUBSTR)


# ── Score with Claude ─────────────────────────────────────────────────────────

SPONSORED_GEO_RULE = (
    "SPONSORED ROLE: this posting offers visa sponsorship or relocation. Damilola "
    "is willing to relocate, so do NOT penalise on-site, hybrid, a named country "
    "or local timezone. Ignore the geography rule below and score on technical "
    "fit and seniority only.\n"
)

# Title gate, applied before scoring. Dec 2026 digests were full of Principal,
# Scientist, Project Manager and technician roles that the scorer rated 70+.
TITLE_BLOCK = re.compile(
    r"\b(principal|staff|lead|head|director|vp|chief|manager|programme|program manager|"
    r"consultant|scientist|research|researcher|robotics?|physical ai|mechanical|"
    r"mechatronics?|technician|graduate|intern(ship)?|sap|copilot|underwriter|"
    r"phd|professor|lecturer|microscopy|hardware|embedded|plc|sales|account executive|"
    r"recruiter|marketing|designer|security|inference|infrastructure|devops|sre)\b", re.I)
TITLE_REQUIRE = re.compile(
    r"\b(ai|a\.i\.|artificial intelligence|automation|automations|llm|agent|agents|agentic|workflow|"
    r"integration|integrations|solutions|genai|gen ai|machine learning engineer|n8n|"
    r"prompt|conversational|chatbot|revops|revenue operations|business systems|finance systems|internal tools)\b", re.I)

MAX_AGE_DAYS = 7
FRESHNESS_SOURCES = ("HN-", "Company-")  # sources that list old postings alongside new ones

def recent_enough(job: dict) -> bool:
    """Drop HN and company-board posts older than MAX_AGE_DAYS. Jobs with no
    parseable date pass, other sources already only return recent listings."""
    if not job.get("source", "").startswith(FRESHNESS_SOURCES):
        return True
    try:
        posted = datetime.fromisoformat(str(job.get("posted", ""))[:10]).replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return datetime.now(timezone.utc) - posted <= timedelta(days=MAX_AGE_DAYS)


def title_fits(title: str) -> bool:
    return bool(TITLE_REQUIRE.search(title)) and not TITLE_BLOCK.search(title)


SCORE_CAPS = """HARD CAPS (apply the lowest that matches, these override everything else):
- Job requires 7+ years experience, or is Principal/Staff/Lead/Head level: max 55.
- Core daily tools are ones the candidate has not used (SAP, Copilot Studio, Power Platform, Salesforce dev, UiPath, Snowflake-heavy data engineering): max 55.
- Not a hands-on building role (project/programme/product manager, consultant, sales, trainer/annotator): max 50.
- ML research, model training, robotics, computer vision, hardware or a science domain the candidate lacks: max 30.
- Description says 'No description available': max 60.
Be sceptical. Only score 80+ when the job is mainly building LLM agents, automations or integrations at a level the candidate can do now.
In the reason, state the biggest gap FIRST, then the fit. Never open with "Strong match".

"""

def score_job(job: dict) -> dict:
    description = job["description"][:3000] if job["description"] else "No description available."
    prompt = f"""Evaluate this job for Damilola Akinbobola.

CANDIDATE PROFILE:
{PROFILE_SUMMARY}

JOB:
Title: {job['title']}
Company: {job['company']}
Location: {job['location']}
Description: {description}

{SPONSORED_GEO_RULE if job.get("remote_verdict") in ("sponsored", "relocation_ask") else ""}{SCORE_CAPS}Score this job 0-100 based on technical skill match, role fit, remote compatibility, seniority match.
Return ONLY a JSON object, no markdown, no explanation outside the JSON:
{{"score": 85, "reason": "Two sentence max."}}"""

    try:
        text = complete_json(prompt)
        # Strip markdown code fences if present
        text = re.sub(r"```json|```", "", text).strip()
        # Extract first JSON object
        match = re.search(r'\{.*?\}', text, re.DOTALL)
        if match:
            result = json.loads(match.group())
            job["score"] = int(result.get("score", 0))
            job["reason"] = result.get("reason", "")
            if job.get("desc_missing") or not job.get("description"):
                job["score"] = min(job["score"], 60)
                job["reason"] += " (Scored on title only: LinkedIn description not checked, open the link to confirm.)"
        else:
            job["score"] = 0
            job["reason"] = "Could not parse score."
    except Exception as e:
        print(f"[Scorer] Error scoring '{job['title']}': {e}")
        job["score"] = 0
        job["reason"] = "Could not score."
    return job


# ── Email digest ──────────────────────────────────────────────────────────────

def build_health_banner(health: dict) -> str:
    """Red banner in the digest when sources go silent, so decay is visible."""
    if not health:
        return ""
    dead = {s: v for s, v in health.items() if v["status"] != "ok"}
    if not dead:
        return ""

    live = len(health) - len(dead)
    rows = ", ".join(
        f"{s} ({v['status']})" if v["status"].startswith("error") else s
        for s, v in sorted(dead.items())
    )
    severity = "#dc2626" if live <= len(health) / 2 else "#f59e0b"
    return f"""
      <div style="border-left:4px solid {severity};background:#fef2f2;padding:12px 16px;
                  margin:16px 0;border-radius:4px;">
        <div style="font-weight:700;color:{severity};font-size:14px;">
          Source health: {live} of {len(health)} producing
        </div>
        <div style="color:#374151;font-size:13px;margin-top:4px;">
          Silent this run: {rows}
        </div>
        <div style="color:#6b7280;font-size:12px;margin-top:6px;">
          Fewer live sources means the feed leans harder on LinkedIn worldwide,
          which is noisier and surfaces more region-locked roles.
        </div>
      </div>"""


def send_digest(jobs: list[dict], health: dict | None = None):
    if not GMAIL_APP_PASSWORD or GMAIL_APP_PASSWORD == "your_gmail_app_password_here":
        print("[Email] Gmail app password not set. Skipping email. Check .env file.")
        return

    top = jobs[:10]
    now = datetime.now().strftime("%d %b %Y, %I:%M %p")
    health_banner = build_health_banner(health or {})

    rows = ""
    for i, j in enumerate(top, 1):
        score = j.get("score", 0)
        if score >= 80:
            color = "#22c55e"
        elif score >= 60:
            color = "#f59e0b"
        else:
            color = "#ef4444"
        verdict = j.get("remote_verdict", "unverified")
        if verdict == "sponsored":
            badge = ('<span style="background:#dbeafe;color:#1e40af;padding:2px 8px;'
                     'border-radius:4px;font-size:11px;font-weight:600;">'
                     f'VISA SPONSORED &middot; {j.get("location","")}</span>')
        elif verdict == "relocation_ask":
            badge = ('<span style="background:#ede9fe;color:#5b21b6;padding:2px 8px;'
                     'border-radius:4px;font-size:11px;font-weight:600;">'
                     f'{j.get("relocation_market","").upper()} &middot; ASK ABOUT SPONSORSHIP</span>')
        elif verdict == "global":
            badge = ('<span style="background:#dcfce7;color:#166534;padding:2px 8px;'
                     'border-radius:4px;font-size:11px;font-weight:600;">GLOBAL REMOTE</span>')
        else:
            badge = ('<span style="background:#fef3c7;color:#92400e;padding:2px 8px;'
                     'border-radius:4px;font-size:11px;font-weight:600;">GEOGRAPHY UNCONFIRMED</span>')

        rows += f"""
        <tr style="border-bottom:1px solid #e5e7eb;">
          <td style="padding:12px 8px;font-weight:bold;color:#6b7280;">{i}</td>
          <td style="padding:12px 8px;">
            <a href="{j['url']}" style="color:#1d4ed8;font-weight:600;text-decoration:none;">{j['title']}</a><br>
            <span style="color:#6b7280;font-size:13px;">{j['company']} &middot; {j['source']}</span><br>
            {badge}
          </td>
          <td style="padding:12px 8px;text-align:center;">
            <span style="background:{color};color:white;padding:4px 10px;border-radius:20px;font-weight:bold;font-size:14px;">{score}</span>
          </td>
          <td style="padding:12px 8px;color:#374151;font-size:13px;">{j.get('reason','')}</td>
          <td style="padding:12px 8px;">
            <a href="{j.get('apply_url', j['url'])}" style="background:#1d4ed8;color:white;padding:6px 14px;border-radius:6px;text-decoration:none;font-size:13px;">Apply</a>
          </td>
        </tr>"""

    html = f"""
    <html><body style="font-family:Arial,sans-serif;max-width:900px;margin:0 auto;padding:20px;">
      <h2 style="color:#111827;">Job Matches - {now}</h2>
      <p style="color:#6b7280;">{len(jobs)} new jobs found and scored. Top {len(top)} shown below.</p>
      {health_banner}
      <table style="width:100%;border-collapse:collapse;margin-top:16px;">
        <thead>
          <tr style="background:#f3f4f6;">
            <th style="padding:10px 8px;text-align:left;color:#6b7280;">#</th>
            <th style="padding:10px 8px;text-align:left;color:#6b7280;">Role</th>
            <th style="padding:10px 8px;text-align:center;color:#6b7280;">Score</th>
            <th style="padding:10px 8px;text-align:left;color:#6b7280;">Why it fits</th>
            <th style="padding:10px 8px;color:#6b7280;">Link</th>
          </tr>
        </thead>
        <tbody>{rows}</tbody>
      </table>
      <p style="margin-top:24px;color:#6b7280;font-size:13px;">
        To apply: open Claude Code and run <code>/applyjob</code> with the job description.<br>
        Or run <code>/reviewjobs</code> to browse all {len(jobs)} matches interactively.
      </p>
    </body></html>"""

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"[Job Bot] {len(jobs)} new AI jobs found - {now}"
    msg["From"] = GMAIL_USER
    msg["To"] = RECIPIENT_EMAIL
    msg.attach(MIMEText(html, "html"))

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(GMAIL_USER, GMAIL_APP_PASSWORD)
            server.sendmail(GMAIL_USER, RECIPIENT_EMAIL, msg.as_string())
        print(f"[Email] Digest sent to {RECIPIENT_EMAIL}")
    except Exception as e:
        print(f"[Email] Failed to send: {e}")


# ── Clean HTML ────────────────────────────────────────────────────────────────

def clean_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# ── Freshness filter (24 hours max) ──────────────────────────────────────────

def parse_posted_date(date_str: str) -> datetime | None:
    if not date_str:
        return None
    # Try RFC 2822 (RSS feeds: "Tue, 07 Jul 2026 12:49:42 +0000")
    try:
        return parsedate_to_datetime(date_str).replace(tzinfo=timezone.utc)
    except Exception:
        pass
    # Try ISO 8601 (Remotive, LinkedIn)
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(date_str[:26], fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except Exception:
            continue
    return None

# How far back to accept a listing, per source.
#
# LinkedIn is a firehose already narrowed to the last 14h by f_TPR=r50400, so a
# 14h window there is free. The curated remote-only boards are the opposite: low
# volume, and listings stay open for weeks. Measured on a live pull of 51 jobs,
# the median age was 13.9 days and a 24h window admitted 5 of them. That single
# constant, not the scrapers, was what starved the feed of curated results.
#
#   window   curated jobs surviving (of 46)
#   24h       5
#   7d       20
#   14d      26
#   30d      41
#
# 14 days keeps postings that are realistically still open without trawling
# archives. Each job is shown once ever thanks to seen_jobs.json, so a wider
# window costs a one-off backfill rather than repeated noise.
CURATED_FRESHNESS_DAYS = 14


def is_fresh(job: dict) -> bool:
    # LinkedIn sets posted=now() at scrape time — not a real post date.
    # LinkedIn already uses f_TPR=r50400 to request only last-14h listings,
    # so all LinkedIn results from a live run are fresh. Trust the API filter.
    if job.get("source") == "LinkedIn":
        return True
    cutoff = datetime.now(timezone.utc) - timedelta(days=CURATED_FRESHNESS_DAYS)
    dt = parse_posted_date(job.get("posted", ""))
    if dt is None:
        return True
    age_days = (datetime.now(timezone.utc) - dt).total_seconds() / 86400
    job["age_days"] = round(age_days, 1)
    fresh = dt >= cutoff
    if not fresh:
        print(f"  [STALE {age_days:.0f}d] Skipping: {job['title']} at {job['company']}")
    return fresh


# ── Remote-work hard filter ───────────────────────────────────────────────────

# Sources that use remote-only APIs/filters — all results are remote-confirmed
REMOTE_CONFIRMED_SOURCES = {
    "Remotive", "RemoteOK", "WeWorkRemotely", "WorkingNomads", "RemoteCo",
    "Jobspresso", "AIJobs", "Wellfound", "Landed",
    # LinkedIn bot uses f_WT=2 (remote-only work type filter)
    "LinkedIn",
}

# Signals in title/description/location that hard-disqualify a job regardless of source
HYBRID_ONSITE_PATTERNS = [
    r"\bhybrid\b",
    r"\bon[- ]?site\b",
    r"\bon[- ]?location\b",
    r"\bin[- ]?office\b",
    r"\bdays? (per week |a week )?in (the )?office\b",
    r"\brequired (to be )?in (the )?office\b",
    r"\boffice[- ]based\b",
    r"\bpresence (in|at) (our )?(office|hq|headquarter)\b",
    # Physical-workplace perks. A company describing its canteen or its city is
    # describing a place it expects you to show up to, whatever the "Remote"
    # location tag says.
    r"\blive and work in\b",
    r"\bcanteens?\b",
    r"\bon every floor\b",
    r"\bgaming corners?\b",
    r"\brelocation (support|assistance|package|allowance)\b",
    r"\bwill relocate\b|\bwilling to relocate\b",
    r"\bfree (lunch|breakfast|meals|snacks)\b",
    r"\bour (office|studio) in\b",
    # Anchored so remote selling points ("no commute", "skip the daily commute")
    # are not mistaken for a commuting requirement.
    r"\bcommutable distance\b",
    r"\bable to commute\b",
    r"\bdaily commute to\b",
    r"\bfree parking\b",
    r"\bparking (?:is )?(?:available|provided|on-?site)\b",
]

# City/country names that, when used as a *work location* signal, disqualify the job.
# These are matched against location field and key phrases in the description.
LOCATION_DISQUALIFIERS = [
    # Germany
    r"\bFrankfurt\b", r"\bBerlin\b", r"\bMunich\b", r"\bMünchen\b",
    r"\bHamburg\b", r"\bCologne\b", r"\bDüsseldorf\b", r"\bStuttgart\b",
    # UK (office)
    r"\bLondon[- ]based\b", r"\bbased in London\b", r"\bLondon office\b",
    # Asia / APAC
    r"\bSingapore[- ]based\b", r"\bbased in Singapore\b",
    r"\bJapan[- ]based\b", r"\bbased in Japan\b", r"\bTokyo office\b",
    r"\bIndia[- ]based\b", r"\bbased in India\b",
    r"\bHyderabad\b", r"\bBangalore\b", r"\bBengaluru\b",
    r"\bPune\b", r"\bChennai\b", r"\bMumbai office\b",
    r"\bPhilippines[- ]based\b", r"\bbased in (?:the )?Philippines\b",
    r"\bPakistan[- ]based\b", r"\bbased in Pakistan\b",
    r"\bMalaysia[- ]based\b", r"\bbased in Malaysia\b",
    # Americas (non-remote)
    r"\bLATAM[- ]only\b", r"\bLatin America only\b",
]

# Country names used for generic location detection.
#
# The previous approach enumerated disqualifying cities and countries by hand,
# which only ever caught the ones already thought of. A Jobgether posting reading
# "looking for an AI Engineer ... based in Brazil" passed cleanly because Brazil
# was not on the list. Enumerating countries once, then matching patterns against
# all of them, catches the whole class instead of one member at a time.
#
# Nigeria is deliberately absent: a posting naming Nigeria is good news.
COUNTRY_NOUNS = [
    "Argentina", "Australia", "Austria", "Bangladesh", "Belgium", "Brazil",
    "Bulgaria", "Canada", "Chile", "China", "Colombia", "Croatia", "Cyprus",
    "Czechia", "Czech Republic", "Denmark", "Egypt", "Estonia", "Finland",
    "France", "Germany", "Ghana", "Greece", "Hungary", "Iceland", "India",
    "Indonesia", "Ireland", "Israel", "Italy", "Japan", "Jordan", "Kenya",
    "Latvia", "Lebanon", "Lithuania", "Luxembourg", "Malaysia", "Malta",
    "Mexico", "Morocco", "Netherlands", "New Zealand", "Norway", "Pakistan",
    "Peru", "Philippines", "Poland", "Portugal", "Qatar", "Romania", "Russia",
    "Saudi Arabia", "Serbia", "Singapore", "Slovakia", "Slovenia",
    "South Africa", "South Korea", "Korea", "Spain", "Sri Lanka", "Sweden",
    "Switzerland", "Taiwan", "Thailand", "Tunisia", "Turkey", "Ukraine",
    "United Arab Emirates", "United Kingdom", "United States", "Uruguay",
    "Vietnam",
]

# Abbreviations and regions that behave like countries in job postings.
COUNTRY_ABBREV = [
    r"U\.?S\.?A?\.?", r"U\.?K\.?", r"UAE", r"EU", r"EEA",
    r"LATAM", r"APAC", r"ANZ",  # EMEA left out on purpose: it includes Nigeria
]

_COUNTRY_ALT = "|".join(
    [re.escape(c) for c in sorted(COUNTRY_NOUNS, key=len, reverse=True)] + COUNTRY_ABBREV
)

# Hiring-anchored location restriction. Each pattern ties the country to the
# candidate, the role, or the hiring act, so "customers across Brazil" or
# "offices in Germany" do not trigger it.
COUNTRY_RESTRICTION_PATTERNS = [
    rf"\blooking for\b.{{0,120}}?\bbased in\s+(?:the\s+)?({_COUNTRY_ALT})\b",
    rf"\b(?:candidate|applicant|role|position|hire|employee|talent|contractor)s?\b"
    rf".{{0,60}}?\b(?:based|located|residing|resident|living)\s+in\s+(?:the\s+)?({_COUNTRY_ALT})\b",
    rf"\bmust be\s+(?:based|located|residing|a resident)\s*(?:in)?\s+(?:the\s+)?({_COUNTRY_ALT})\b",
    rf"\b({_COUNTRY_ALT})[-\s]based\s+(?:candidate|applicant|role|position|team member|employee)s?\b",
    rf"\bopen (?:only )?to\s+(?:candidates|applicants|residents)?\s*(?:in|from|based in)\s+"
    rf"(?:the\s+)?({_COUNTRY_ALT})\b",
    rf"\bresidents? of\s+(?:the\s+)?({_COUNTRY_ALT})\b",
    rf"\bwork(?:ing)? (?:rights?|permit|authoriz(?:ation|ed)|eligib(?:le|ility))\s+(?:in|for)\s+"
    rf"(?:the\s+)?({_COUNTRY_ALT})\b",
    rf"\bhiring in\s+(?:the\s+)?({_COUNTRY_ALT})\s+only\b",
    rf"\bthis (?:role|position) is\s+(?:based\s+)?in\s+(?:the\s+)?({_COUNTRY_ALT})\b",
    # Bare form, kept last. Broader, and the reason a posting like Jobgether's
    # is caught even when phrased outside the templates above.
    rf"\bbased in\s+(?:the\s+)?({_COUNTRY_ALT})\s*[.,;]",
]

# A country name inside the company name usually marks a national subsidiary
# ("Cimpress India", "TCS Ireland"), which hires into that country's entity
# whatever the location tag says. Nouns only: demonyms would misfire on names
# like American Express.
COMPANY_COUNTRY_PATTERN = (
    rf"(?:^|\s|[(\-,])({'|'.join(re.escape(c) for c in sorted(COUNTRY_NOUNS, key=len, reverse=True))})"
    rf"(?:$|\s|[)\-,])"
)


def country_restriction(job: dict) -> str | None:
    """Return the country this posting is tied to, or None."""
    company = job.get("company", "") or ""
    m = re.search(COMPANY_COUNTRY_PATTERN, company)
    if m:
        return f"company name names {m.group(1)}"

    text = f"{job.get('title','')} {job.get('description','')}"
    for pat in COUNTRY_RESTRICTION_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return f"restricted to {m.group(1)}"
    return None


# Timezone requirements that imply physical presence or exclude UTC+1
TIMEZONE_DISQUALIFIERS = [
    r"\bPKT\b",           # Pakistan
    r"\bIST\b.*\bhours?\b",  # India Standard Time
    r"\bJST\b",           # Japan
    r"\bSGT\b",           # Singapore
    r"\bPhilippine[s]? time\b",
    r"\bmust overlap with (?:PST|EST|CST|MST)\b",
    r"\bUS[- ]hours?\b", r"\bUS[- ]timezone\b",
]

# Non-English title signals (m/w/d, H/F are German/French gender markers in job titles)
NON_ENGLISH_TITLE_PATTERNS = [
    r"\bm/w/d\b", r"\bm/f/d\b", r"\bw/m/d\b",
    r"\(H/F\)", r"\bH/F\b",
    r"[^\x00-\x7F]{3,}",  # 3+ consecutive non-ASCII chars (CJK, Cyrillic)
]

# Words that appear in essentially every English job posting. If a description
# of reasonable length contains almost none of them, the posting is not English.
# This catches Romance-language posts (Portuguese/Spanish/French/Italian) that
# use mostly-ASCII text and therefore slip past the non-ASCII check above.
ENGLISH_STOPWORDS = [
    "the", "and", "with", "for", "you", "are", "will", "have", "your",
    "our", "this", "that", "from", "work", "team", "role",
]

# Function words specific to the languages we actually see in these feeds.
# Requiring positive evidence here prevents terse English bullet-list postings
# (which naturally contain few stopwords) from being misread as non-English.
FOREIGN_FUNCTION_WORDS = [
    # Portuguese / Spanish
    "de", "para", "que", "com", "uma", "dos", "das", "por", "una", "los",
    "las", "del", "como", "experiencia", "conhecimento", "vaga", "empresa",
    # French
    "les", "des", "vous", "nous", "votre", "pour", "dans", "avec",
    # German
    "und", "der", "die", "das", "mit", "wir", "sie", "für", "eine",
    # Italian
    "della", "delle", "nostro", "azienda",
]

# Employment-region markers. These signal the employer hires into a specific
# country's payroll/benefits system. LinkedIn's f_WT=2 filter only means the
# WORK is performed remotely — it does NOT mean the company hires globally.
# A US company hiring a US-based remote employee is still f_WT=2, so these
# markers are the only reliable way to catch region-locked "remote" roles.
EMPLOYMENT_REGION_MARKERS = [
    # US payroll / benefits / tax
    (r"\b401\s?\(?k\)?\b",                       "US 401(k)"),
    (r"\bW-?2\b",                                 "US W-2"),
    (r"\bmedical,?\s*dental,?\s*(and\s*)?vision\b", "US health benefits"),
    (r"\bdental (and|&) vision\b",                "US health benefits"),
    (r"\bH-?1B\b",                                "US visa sponsorship"),
    (r"\bgreen card\b",                           "US green card"),
    (r"\bFLSA\b|\bEEO\b|\bADA\b",                 "US employment law"),
    (r"\bin-person offsites?\b",                  "in-person offsites"),
    # Explicit national salary bands imply national payroll. Two shapes:
    # a currency-prefixed range ($120,000 - $190,000) and a currency-suffixed
    # one (123,200.00 - 193,600.00 USD), which Proofpoint used and the
    # prefix-only pattern missed.
    # Allow a currency code to sit between the figure and the separator, as in
    # "$127,000 USD - $145,000 USD" (Tebra), which a dash-adjacent pattern misses.
    (r"[$£€]\s?\d{2,3},\d{3}(?:\.\d{2})?\s*(?:USD|CAD|AUD|GBP|EUR)?\s*(?:to|-|–|—)\s*"
     r"[$£€]?\s?\d{2,3},\d{3}",                    "currency salary band"),
    (r"\d{2,3},\d{3}(?:\.\d{2})?\s*(?:USD|CAD|AUD|GBP|EUR)\s*(?:to|-|–|—)\s*"
     r"\d{2,3},\d{3}(?:\.\d{2})?\s*(?:USD|CAD|AUD|GBP|EUR)", "currency-suffixed salary band"),
    (r"\d{2,3},\d{3}(?:\.\d{2})?\s*(?:to|-|–|—)\s*\d{2,3},\d{3}(?:\.\d{2})?\s*(?:USD|CAD|AUD|GBP|EUR)",
                                                  "currency-suffixed salary band"),
    # US pay-transparency and geo-banding language
    (r"\bpay transparency\b",                     "US pay transparency law"),
    (r"\bCalifornia residents\b",                 "US state privacy notice"),
    (r"\bgeo[- ]?zones?\b",                       "US geo-zone pay banding"),
    (r"\bZone \d\b[^.]{0,40}\bNational Average\b", "US geo-zone pay banding"),
    (r"\bveteran (?:or disability )?status\b",    "US EEO language"),
    (r"£\s?\d{2,3},\d{3}",                        "GBP salary band"),
    (r"\bCAD\s?\$?\d{2,3},\d{3}",                 "CAD salary band"),
    # Pay banded by US metro or state is a US-payroll tell on its own
    (r"\bBase Pay Range\b",                       "US metro pay banding"),
    (r"\bSF Bay Area\b|\bBay Area\b",             "US metro pay banding"),
    (r"\b(?:New York City )?Metro Area\b",        "US metro pay banding"),
    # UK / EU payroll
    (r"\bNational Insurance\b",                   "UK payroll"),
    (r"\bpension scheme\b",                       "UK/EU pension"),
]

# "Remote, but really we want you near an office" patterns
SOFT_LOCATION_PREFERENCE = [
    r"remote[- ]first,?\s*(with\s*)?(a\s*)?preference for candidates in",
    r"preference (given )?to candidates (located |based )?in",
    r"remote\s*[-–—]\s*(India|Philippines|Pakistan|Brazil|Mexico|Poland|Ukraine|Vietnam)",
    r"headquarters:\s*remote\s*[-–—]\s*\w+",
    r"remote \(?(US|USA|United States|UK|EU|Canada|APAC|LATAM)\)?[- ]only",
    r"\bopen to remote (?:candidates )?(?:within|in) (?:the )?(US|USA|United States|UK|EU|Canada)\b",
]

# Positive evidence that the employer genuinely hires without geographic limits.
#
# These must describe the HIRING POLICY, not the company's footprint. Phrases
# like "globally distributed teams" or "clients worldwide" describe what the
# company looks like, not where it can employ you, and matching them produced a
# false GLOBAL verdict on an on-site Shanghai role (Virtuos, Aug 2026). Keep
# every pattern here anchored to hiring, working, or applying.
GLOBAL_REMOTE_SIGNALS = [
    r"\bwork from anywhere\b",
    r"\banywhere in the world\b",
    r"\bfully (?:distributed|remote),? globally\b",
    r"\bhire (?:from )?(?:anywhere|globally|worldwide)\b",
    r"\bwe hire (?:in|from) (?:any|every) country\b",
    r"\bno location restrictions?\b",
    r"\bwork from any (?:country|timezone|time zone)\b",
    r"\bopen to (?:candidates|applicants) (?:from )?(?:anywhere|worldwide|any country)\b",
    r"\bapplicants? from (?:any country|anywhere|Africa|Nigeria)\b",
    r"\b(?:employ|hiring) (?:in|across) \d+\+? countries\b",
]


# "Work from anywhere" is also the name of a common PERK: a few weeks a year
# when staff may work abroad. That is the opposite of a global hiring policy,
# and Proofpoint's "three-week Work from Anywhere option" produced a false
# GLOBAL verdict on a role priced by US metro. Neutralise the perk phrasing
# before testing for genuine worldwide-hiring language.
# Location values that carry no geographic restriction. Anything else in a
# structured location field names a place and is treated as a restriction.
GENERIC_LOCATION = re.compile(
    r"\s*(?:remote|remote\s*/?\s*(?:global|worldwide|anywhere)|global(?:ly)?|"
    r"worldwide|anywhere|any\s*where|distributed|n/?a|unspecified|-|)\s*",
    re.IGNORECASE,
)

WFA_PERK_PATTERN = re.compile(
    r"\b(?:\d+|one|two|three|four|five|six|eight|twelve)[- ]weeks?\s+"
    r"(?:of\s+)?(?:paid\s+)?work[ -]from[ -]anywhere\b"
    r"|\bwork from anywhere\s+(?:option|policy|perk|benefit|program|programme|days?|weeks?)\b",
    re.IGNORECASE,
)


def _looks_non_english(text: str) -> bool:
    """
    True only when a description is both sparse in English stopwords AND rich in
    foreign function words. Requiring both avoids flagging terse English
    requirement lists, which legitimately contain very few stopwords.
    """
    if len(text) < 400:
        return False  # too short to judge reliably
    low = text.lower()
    english = sum(1 for w in ENGLISH_STOPWORDS if re.search(rf"\b{w}\b", low))
    foreign = sum(1 for w in FOREIGN_FUNCTION_WORDS if re.search(rf"\b{w}\b", low))
    return english < 6 and foreign >= 5


# Requirements Damilola cannot meet from Nigeria, checked on Finland/Germany
# relocation roles (Dec 2026): local-language fluency, security clearance,
# already living in the country.
RELOCATION_BLOCKERS = re.compile(
    r"\b(fluen\w*|proficien\w*|native|business[- ]level|C1|C2)\b[^.]{0,60}\b(German|Dutch|Arabic)\b"
    r"|\b(German|Dutch|Arabic)\b[^.]{0,40}\b(fluen\w*|proficien\w*|native|C1|C2|must|required)\b"
    r"|security clearance|\b(?-i:NATO)\b|must be based in[- ]country|must (already )?(be based|reside|live) in (Finland|Germany)",
    re.IGNORECASE)


def classify_remote(job: dict) -> tuple[str, str]:
    """
    Classify how confidently a Nigeria-based candidate can take this job.

    Returns (verdict, note) where verdict is one of:
      "region_locked" - clear evidence the role is tied to a country. Drop it.
      "global"        - positive evidence of worldwide hiring. Safe to list.
      "unverified"    - remote work, but no statement either way on geography.
                        Keep, but surface the uncertainty rather than implying
                        it is confirmed remote-for-Nigeria.
    """
    title    = job.get("title", "") or ""
    location = job.get("location", "") or ""
    desc     = job.get("description", "") or ""
    combined = f"{title} {location} {desc}"

    # 0. Germany target employers (relocation playbook, Dec 2026).
    #    Sponsorship is often not stated, but the specialist routes make it
    #    workable, so keep English roles and flag them to ask the employer.
    #    Checked before the title rule because "(m/f/d)" is normal in German ads.
    if job.get("relocation_market") and RELOCATION_BLOCKERS.search(desc):
        return "region_locked", f"relocation blocker: {RELOCATION_BLOCKERS.search(desc).group(0)[:40]}"
    if job.get("relocation_market") and not _looks_non_english(desc):
        if offers_sponsorship(desc):
            return "sponsored", f"visa sponsorship or relocation offered ({location[:30] or 'location n/a'})"
        if job.get("licensed_sponsor"):
            return "relocation_ask", f"{job['relocation_market']} role at a verified visa sponsor, not stated in ad: ask the employer"
        return "relocation_ask", f"{job['relocation_market']} role, sponsorship not stated: ask the employer"

    # 1. Non-English posting — implies the role is served by a local market
    for pat in NON_ENGLISH_TITLE_PATTERNS:
        if re.search(pat, title, re.IGNORECASE):
            return "region_locked", "non-English title"
    if _looks_non_english(desc):
        return "region_locked", "non-English description"

    # 1b. Visa sponsorship / relocation offered. Location, hybrid and on-site
    #     stop mattering because the employer will move the candidate there.
    if offers_sponsorship(desc):
        return "sponsored", f"visa sponsorship or relocation offered ({location[:30] or 'location n/a'})"


    # 2. Structured location field. The curated boards (Himalayas, RemoteOK,
    #    WorkingNomads) return a real value here such as "Portugal", "South
    #    Korea" or "Europe, North America" rather than a blanket "Remote".
    #    When present it is the most reliable geography signal available, so
    #    trust it over anything inferred from the prose.
    loc = location.strip()
    if loc:
        # An explicit global tag from a curated board is positive evidence, not
        # merely an absence of restriction, so check it before the generic set.
        if re.search(r"\b(?:Africa|Nigeria|Worldwide|Global(?:ly)?|Anywhere)\b",
                     loc, re.IGNORECASE):
            return "global", f"location field open worldwide: {loc[:40]}"
        if re.search(r"EMEA|Europe, Middle East (and|&) Africa", loc, re.IGNORECASE):
            return "unverified", f"location field is a region that includes Nigeria: {loc[:40]}"
        if not GENERIC_LOCATION.fullmatch(loc):
            return "region_locked", f"location field restricts to: {loc[:40]}"

    # 3. Hybrid / on-site
    for pat in HYBRID_ONSITE_PATTERNS:
        if re.search(pat, combined, re.IGNORECASE):
            return "region_locked", "hybrid/onsite requirement"

    # 3. Named work locations
    for pat in LOCATION_DISQUALIFIERS:
        if re.search(pat, combined, re.IGNORECASE):
            return "region_locked", "named work location"

    # 3b. Generic country restriction, in the description or the company name
    country = country_restriction(job)
    if country:
        return "region_locked", country

    # 4. Timezone requirements
    for pat in TIMEZONE_DISQUALIFIERS:
        if re.search(pat, combined, re.IGNORECASE):
            return "region_locked", "timezone requirement"

    # 5. "Remote but prefer near an office" / country-scoped remote
    for pat in SOFT_LOCATION_PREFERENCE:
        if re.search(pat, combined, re.IGNORECASE):
            return "region_locked", "remote scoped to a region"

    # 6. Country payroll/benefits markers — the signal f_WT=2 cannot see
    for pat, label in EMPLOYMENT_REGION_MARKERS:
        if re.search(pat, combined, re.IGNORECASE):
            return "region_locked", f"employment-region marker ({label})"

    # 7. Positive global-hiring evidence, with perk phrasing stripped first
    global_text = WFA_PERK_PATTERN.sub(" ", combined)
    for pat in GLOBAL_REMOTE_SIGNALS:
        if re.search(pat, global_text, re.IGNORECASE):
            return "global", "explicit global hiring"

    # 8. Remote work confirmed by source, geography simply never stated
    if job.get("source") in REMOTE_CONFIRMED_SOURCES:
        return "unverified", "remote work confirmed, hiring geography not stated"

    explicit_remote = re.search(
        r"\b(fully remote|100%\s*remote|remote[- ]first|remote[- ]ok|"
        r"remote[- ]friendly|work from home|location[:\s]+remote)\b",
        combined, re.IGNORECASE
    )
    if explicit_remote:
        return "unverified", "remote stated, hiring geography not stated"

    return "region_locked", "no remote confirmation"


def is_remote_compatible(job: dict) -> bool:
    """
    Drop region-locked roles before they reach the scorer. Surviving jobs are
    tagged with `remote_verdict` / `remote_note` so the digest and /reviewjobs
    can distinguish confirmed-global roles from merely-unverified ones.
    """
    verdict, note = classify_remote(job)
    job["remote_verdict"] = verdict
    job["remote_note"] = note

    if verdict == "region_locked":
        print(f"  [REMOTE-SKIP {note}] {job.get('title','')}")
        return False
    return True


# ── Eligibility check (location restrictions) ─────────────────────────────────

# Patterns that signal the job is restricted to regions that exclude Nigeria
EXCLUDE_PATTERNS = [
    r"only welcome[s]? applications from\s+(?:Americas?|Europe|Israel|US|UK|Canada|Australia)",
    r"must be (?:located|based|residing|resident) in\s+(?:the\s+)?(?:US|USA|United States|UK|Europe|Canada|Australia)",
    r"must be (?:authorized|eligible) to work in the (?:US|USA|United States|UK)",
    r"(?:US|USA|United States)[- ](?:only|based|citizens? only|residents? only)",
    r"candidates? must (?:reside|live|be located) in",
    r"within \d+ (?:miles?|km) of",
    r"open (?:only )?to (?:US|UK|EU|European|American) (?:residents?|citizens?|applicants?)",
    r"not available (?:in|for) (?:Nigeria|Africa)",
    r"LATAM[- ]only|Latin America only",
    r"Oceania[- ]only",
]

# Patterns that explicitly include Nigeria or Africa or are truly global
INCLUDE_PATTERNS = [
    r"anywhere in the world",
    r"worldwide",
    r"all countries",
    r"no location restriction",
    r"open to all",
    r"Africa",
    r"Nigeria",
    r"global",
]

def is_eligible(job: dict) -> bool:
    description = (job.get("description", "") + " " + job.get("location", "")).lower()
    title = job.get("title", "")

    # Sponsored roles are expected to name a country; that is the point.
    if job.get("remote_verdict") in ("sponsored", "relocation_ask"):
        return True

    # Check explicit exclusions
    for pattern in EXCLUDE_PATTERNS:
        if re.search(pattern, description, re.IGNORECASE):
            print(f"  [INELIGIBLE - location restricted] Skipping: {title}")
            return False

    # Check explicit inclusions (override any ambiguity)
    for pattern in INCLUDE_PATTERNS:
        if re.search(pattern, description, re.IGNORECASE):
            return True

    # If location field contains only specific non-eligible regions, skip
    location = job.get("location", "").lower()
    ineligible_locations = [
        "united states only", "us only", "usa only", "uk only",
        "americas, europe, israel", "latam only", "oceania",
        "harrisburg", "sacramento",  # specific city requirements
    ]
    for loc in ineligible_locations:
        if loc in location:
            print(f"  [INELIGIBLE - location] Skipping: {title} ({job.get('location', '')})")
            return False

    return True


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print(f"\n{'='*60}")
    print(f"Job Bot starting at {datetime.now().strftime('%d %b %Y %H:%M')}")
    print(f"{'='*60}\n")

    seen = load_seen()
    try:
        seen_ts = json.loads(SEEN_FILE.read_text(encoding="utf-8")) if SEEN_FILE.exists() else {}
        if isinstance(seen_ts, list):
            seen_ts = {}
    except (json.JSONDecodeError, ValueError):
        seen_ts = {}
    all_jobs = []

    # Fetch from all sources — each wrapped so one failure never kills the run.
    # Health is recorded per source so a dead scraper shows up in the digest
    # instead of silently shrinking the feed. Eight of these produced nothing
    # for weeks in Aug 2026 and nobody noticed, because the only signal was a
    # print buried in the GitHub Actions log.
    # Retired Aug 2026 after each was verified dead at the endpoint, not merely
    # unlucky. They cost roughly 50s per run in connection timeouts for nothing:
    #   RemoteCo   - connection times out (WinError 10060)
    #   Jobspresso - RSS returns 200 but an empty channel, no items
    #   AIJobs     - feed URL 404s
    #   Wellfound  - jobs.json returns 403, needs authentication now
    #   Indeed     - returns nothing, blocks automated access
    # Re-enable any of them if the endpoint comes back.
    RETIRED = [fetch_remoteco, fetch_jobspresso, fetch_aijobs,
               fetch_wellfound, fetch_indeed]

    source_health = {}
    for fetcher in [
        fetch_remotive, fetch_wwr, fetch_remoteok, fetch_arbeitnow,
        fetch_jobicy, fetch_himalayas, fetch_workingnomads,
        fetch_linkedin, fetch_linkedin_sponsored, fetch_company_boards,  # fetch_thehub dropped with Finland, 20 Dec 2026
        fetch_hn_hiring,
    ]:
        label = fetcher.__name__.replace("fetch_", "")
        t0 = time.time()
        try:
            got = fetcher()
            all_jobs += got
            source_health[label] = {
                "count": len(got),
                "status": "ok" if got else "empty",
                "seconds": round(time.time() - t0, 1),
            }
        except Exception as e:
            print(f"[{fetcher.__name__}] Fatal error, skipping: {e}")
            source_health[label] = {
                "count": 0,
                "status": f"error: {type(e).__name__}",
                "seconds": round(time.time() - t0, 1),
            }

    healthy = [s for s, v in source_health.items() if v["status"] == "ok"]
    dead    = [s for s, v in source_health.items() if v["status"] != "ok"]
    print(f"\nSource health: {len(healthy)} producing, {len(dead)} silent")
    for s, v in sorted(source_health.items(), key=lambda kv: -kv[1]["count"]):
        print(f"  {s:<16} {v['count']:>4} jobs  {v['seconds']:>6}s  {v['status']}")
    SOURCE_HEALTH_FILE.write_text(json.dumps({**source_health, visa_digest.KEY: visa_digest.load_state(SOURCE_HEALTH_FILE)}, indent=2), encoding="utf-8")

    print(f"\nTotal raw jobs: {len(all_jobs)}")

    # Filter 1: 24-hour freshness only
    fresh_jobs = [j for j in all_jobs if is_fresh(j)]
    print(f"Fresh jobs (within 24h): {len(fresh_jobs)}")

    # Filter 2: remote compatibility (hybrid/onsite/location/timezone signals)
    remote_jobs = [j for j in fresh_jobs if is_remote_compatible(j)]
    print(f"Remote-compatible jobs: {len(remote_jobs)}")

    # Filter 3: location eligibility (explicit country/region restrictions)
    eligible_jobs = [j for j in remote_jobs if is_eligible(j)]
    before = len(eligible_jobs)
    eligible_jobs = [j for j in eligible_jobs if recent_enough(j)]
    print(f"Freshness filter dropped {before - len(eligible_jobs)} jobs older than {MAX_AGE_DAYS} days")
    before = len(eligible_jobs)
    eligible_jobs = [j for j in eligible_jobs if title_fits(j.get("title", ""))]
    print(f"Title filter dropped {before - len(eligible_jobs)} off-profile titles")
    print(f"Eligible jobs (no location block): {len(eligible_jobs)}")

    # Deduplicate
    new_jobs = []
    for j in eligible_jobs:
        jid, rkey = job_id(j["url"]), role_key(j)
        if j["url"] and jid not in seen and rkey not in seen:
            new_jobs.append(j)
            seen.add(jid)
            seen.add(rkey)

    print(f"New (unseen) jobs: {len(new_jobs)}")

    if not new_jobs:
        print("No new jobs found this run.")
        return

    # Prioritise curated remote-only boards ahead of LinkedIn in the scoring
    # queue. LinkedIn is searched with location=Worldwide, which is correct for
    # finding globally-open roles but also the noisiest source by a distance.
    # When the scoring budget is the binding constraint, spend it on the boards
    # that only list remote work in the first place.
    CURATED_FIRST = ["Himalayas", "WeWorkRemotely", "RemoteOK", "Remotive",
                     "WorkingNomads", "Jobicy", "Arbeitnow"]
    def source_rank(j):
        src = j.get("source", "")
        if src in CURATED_FIRST:
            return CURATED_FIRST.index(src)
        # Company boards last: many ML research roles, the scorer filters them
        return len(CURATED_FIRST) + (1 if src.startswith("Company-") else 0)
    new_jobs.sort(key=source_rank)

    # Score with Claude (cap at 50 to control API cost)
    to_score = new_jobs[:50]
    print(f"\nScoring {len(to_score)} jobs with Claude...")
    scored = []
    for i, job in enumerate(to_score, 1):
        print(f"  Scoring {i}/{len(to_score)}: {job['title']} at {job['company']}")
        scored.append(score_job(job))
        time.sleep(0.5)

    # Sort by score
    scored.sort(key=lambda x: x["score"], reverse=True)

    # Stamp each job with the batch run time so reviewers can filter by age
    batch_ts = datetime.now(timezone.utc).isoformat()
    for j in scored:
        j["scraped_at"] = batch_ts

    # Save results. Keep the previous runs' jobs from the last 48 hours as well,
    # so a quiet run never wipes a good batch before /reviewjobs sees it.
    keep = list(scored)  # copy: appending old jobs must not leak them into the digest
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=48)
        urls = {j["url"] for j in scored}
        for old in json.loads(LATEST_FILE.read_text(encoding="utf-8")):
            ts = old.get("scraped_at", "")
            if old.get("url") not in urls and ts and datetime.fromisoformat(ts) >= cutoff:
                keep.append(old)
                urls.add(old.get("url"))
    except Exception as e:
        print(f"[Save] Could not merge previous jobs_latest.json: {e}")
    keep.sort(key=lambda j: j.get("score", 0), reverse=True)
    LATEST_FILE.write_text(json.dumps(keep, indent=2, ensure_ascii=False), encoding="utf-8")
    save_seen(seen, seen_ts)

    print(f"\nTop 5 matches:")
    for j in scored[:5]:
        print(f"  [{j['score']}] {j['title']} at {j['company']} ({j['source']})")

    # Send email
    high_quality = [j for j in scored if j["score"] >= 70]
    if high_quality:
        send_digest(high_quality, source_health)
    else:
        print("[Email] No jobs scored 70+, skipping digest.")

    print(f"\nDone. {len(scored)} jobs scored, saved to jobs_latest.json")


if __name__ == "__main__":
    main()
    # Once a day: visa jobs whose description was blocked (they can never reach 70+)
    try:
        print("[Visa digest]", visa_digest.run(SOURCE_HEALTH_FILE, LATEST_FILE, GMAIL_USER, GMAIL_APP_PASSWORD, RECIPIENT_EMAIL))
    except Exception as e:
        print(f"[Visa digest] Skipped: {type(e).__name__}")
