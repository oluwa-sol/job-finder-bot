"""One short email a day for visa and relocation jobs whose LinkedIn description was blocked.

Those jobs are scored on the title only and capped at 60, so they never reach the 70+ digest.
This lists them once a day, clearly marked "title only", with one line showing the bot is alive.
State (last send time, posts checked since) lives under "_visa_digest" in source_health.json,
which every run already saves to the repo.
"""
import html, json, re, smtplib
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

KEY = "_visa_digest"
WAT = timezone(timedelta(hours=1))   # Nigeria, no daylight saving
SEND_FROM_HOUR = 7                   # first run after 7am sends it
MAX_LISTED = 15
# Titles that point to a local-language job. Listed last, not hidden.
LOCAL_LANGUAGE = re.compile(r"\((?:m/w|w/m|m/f/d|f/m/d|gn\b|all genders\))|m/w/d|w/m/d|\b(?:mit|und|für|im|schwerpunkt|entwickler|ontwikkelaar|medewerker|voor|bij)\b|speaking", re.I)


def load_state(health_file) -> dict:
    try:
        return json.loads(health_file.read_text(encoding="utf-8")).get(KEY) or {}
    except Exception:
        return {}


def pending(jobs: list[dict], last_sent: str) -> list[dict]:
    """Blocked-description visa jobs found since the last email, best first."""
    out = [j for j in jobs if j.get("desc_missing") and j.get("scraped_at", "") > (last_sent or "")]
    return sorted(out, key=lambda j: (bool(LOCAL_LANGUAGE.search(j.get("title", ""))), -j.get("score", 0)))


def is_due(state: dict, now: datetime) -> bool:
    local = now.astimezone(WAT)
    if local.hour < SEND_FROM_HOUR:
        return False
    last = state.get("last_sent")
    return not last or datetime.fromisoformat(last).astimezone(WAT).date() < local.date()


def build_email(jobs: list[dict], state: dict, now: datetime) -> tuple[str, str]:
    e = lambda v: html.escape(str(v or ""), quote=True)
    day = now.astimezone(WAT).strftime("%d %b %Y")
    n = len(jobs)
    subject = f"[Job Bot] {n} visa job{'' if n == 1 else 's'} to check by hand - {day}" if n else f"[Job Bot] Alive, no new visa jobs - {day}"
    rows = ""
    for i, j in enumerate(jobs[:MAX_LISTED], 1):
        tag = ('<br><span style="background:#fef3c7;color:#92400e;padding:2px 8px;border-radius:4px;font-size:11px;">MAY NEED THE LOCAL LANGUAGE</span>'
               if LOCAL_LANGUAGE.search(j.get("title", "")) else "")
        rows += f"""
        <tr style="border-bottom:1px solid #e5e7eb;">
          <td style="padding:12px 8px;color:#6b7280;">{i}</td>
          <td style="padding:12px 8px;"><a href="{e(j.get('url'))}" style="color:#1d4ed8;font-weight:600;text-decoration:none;">{e(j.get('title'))}</a><br>
            <span style="color:#6b7280;font-size:13px;">{e(j.get('company'))} &middot; {e(j.get('location'))}</span>{tag}</td>
        </tr>"""
    more = f'<p style="color:#6b7280;font-size:13px;">Plus {n - MAX_LISTED} more in jobs_latest.json.</p>' if n > MAX_LISTED else ""
    intro = ("<p><b>Title only, check by hand.</b> LinkedIn blocked these descriptions, so the bot could not check the duties, "
             "the language or the sponsorship. Open the link and look for visa or relocation support before applying.</p>") if n else \
            "<p>No new visa or relocation jobs with blocked descriptions since the last email.</p>"
    alive = f"The bot is running: {state.get('runs', 0)} run{'' if state.get('runs') == 1 else 's'} since the last email, about {state.get('posts', 0) // max(1, state.get('runs', 0))} posts checked each time. Jobs scoring 70+ still come in their own email."
    body = f"""<html><body style="font-family:Arial,sans-serif;max-width:700px;margin:0 auto;padding:20px;color:#374151;">
      <h2 style="color:#111827;">Visa jobs to check - {day}</h2>{intro}
      <table style="width:100%;border-collapse:collapse;">{rows}</table>{more}
      <p style="margin-top:24px;color:#6b7280;font-size:13px;">{alive}</p>
    </body></html>"""
    return subject, body


def run(health_file, latest_file, user, password, recipient, now=None, send=None) -> str:
    """Count this run, and send the daily email if it is due. Returns what happened."""
    now = now or datetime.now(timezone.utc)
    health = json.loads(health_file.read_text(encoding="utf-8"))
    state = health.get(KEY) or {}
    state["runs"] = state.get("runs", 0) + 1
    state["posts"] = state.get("posts", 0) + sum(v.get("count", 0) for k, v in health.items() if k != KEY)
    result = "not due"
    try:
        if is_due(state, now):
            if send is None and (not user or not password):
                result = "no email login set"
            else:
                jobs = pending(json.loads(latest_file.read_text(encoding="utf-8")), state.get("last_sent", ""))
                subject, body = build_email(jobs, state, now)
                (send or _smtp)(user, password, recipient, subject, body)
                state = {"last_sent": now.isoformat(), "runs": 0, "posts": 0}
                result = f"sent, {len(jobs)} jobs"
    except Exception as err:          # keep last_sent, so the next run tries again
        result = f"failed: {type(err).__name__}"
    health[KEY] = state
    health_file.write_text(json.dumps(health, indent=2), encoding="utf-8")
    return result


def _smtp(user, password, recipient, subject, body):
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subject, user, recipient
    msg.attach(MIMEText(body, "html"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(user, password)
        s.sendmail(user, recipient, msg.as_string())
