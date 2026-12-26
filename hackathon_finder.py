"""Weekly hackathon email: AI hackathons from Devpost, paid contests from Superteam Earn, online ETHGlobal events.

  python hackathon_finder.py --dry-run     write hackathons_preview.html, send nothing
  python hackathon_finder.py               send the email (GMAIL_USER, GMAIL_APP_PASSWORD, RECIPIENT_EMAIL)

DoraHacks and Devfolio do not allow bots, so the email links to them for a manual check.
"""
import argparse, html, json, math, os, re, smtplib, sys, time
from datetime import date, datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import requests

HERE = Path(__file__).parent
SEEN = HERE / "seen_hackathons.json"
UA = {"User-Agent": "hackathon-finder/1.0 (weekly personal digest)"}
MIN_DAYS = 14          # enough time to build something decent
MIN_PRIZE = 1000       # USD
MAX_SHOWN = 8

# What we can win with, and what is off-profile
FIT = {"automation": 4, "agent": 4, "workflow": 4, "robotic process": 4, "voice": 3, "communication": 2, "fintech": 3, "finance": 3,
       "enterprise": 2, "productivity": 2, "machine learning/ai": 2, "blockchain": 3, "web3": 3, "crypto": 3, "solana": 3,
       "health": 1, "social good": 1, "databases": 1, "open ended": 1, "low/no code": 4}
MISFIT = {"ar/vr": -5, "gaming": -4, "game": -3, "quantum": -5, "robotics": -4, "iot": -2, "space": -2, "music": -2, "kids": -6, "high school": -8, "student": -5}


def get(url, **params):
    r = requests.get(url, params=params, headers=UA, timeout=30)
    r.raise_for_status()
    return r


def parse_end(text):
    """'Nov 18, 2026 - Feb 01, 2027' | 'Dec 20 - 27, 2026' | 'Jan 08, 2027' -> last date."""
    text = (text or "").strip()
    year = re.search(r"(\d{4})\s*$", text)
    if not year:
        return None
    end = re.split(r"\s+-\s+", text)[-1]
    month = re.search(r"[A-Z][a-z]{2}", end) or re.search(r"[A-Z][a-z]{2}", text)
    day = re.search(r"\b(\d{1,2})\b(?!\d)", re.sub(r"\d{4}", "", end))
    if not (month and day):
        return None
    try:
        return datetime.strptime(f"{month.group()} {day.group(1)} {year.group(1)}", "%b %d %Y").date()
    except ValueError:
        return None


def parse_usd(raw):
    """Dollar prizes only. Other currencies return None so we never compare rupees to dollars."""
    t = html.unescape(re.sub(r"<[^>]+>", "", raw or "")).strip()
    return int(re.sub(r"\D", "", t)) if re.fullmatch(r"\$\s?[\d,]+", t) else None


def fit_score(h):
    text = (h["title"] + " " + " ".join(h["themes"])).lower()
    s = sum(v for k, v in {**FIT, **MISFIT}.items() if k in text)
    s += math.log10(max(h["prize"], 1)) * 2                  # prize matters, but not linearly
    s -= math.log10(max(h["people"], 10)) * 1.5              # crowded ones are harder to win
    return round(s, 1)


def devpost():
    out, page, total = [], 1, None
    while total is None or (page - 1) * 9 < total:
        d = get("https://devpost.com/api/hackathons", **{"status[]": ["open", "upcoming"], "page": page}).json()
        total = d["meta"]["total_count"]
        if not d["hackathons"] or page > 40:
            break
        for h in d["hackathons"]:
            end, prize = parse_end(h["submission_period_dates"]), parse_usd(h["prize_amount"])
            if h["displayed_location"]["location"] != "Online" or h.get("invite_only") or not end or not prize:
                continue
            if prize < MIN_PRIZE or not h.get("prizes_counts", {}).get("cash") or (end - date.today()).days < MIN_DAYS:
                continue
            out.append({"id": f"devpost-{h['id']}", "title": h["title"].strip(), "url": h["url"], "prize": prize, "end": end,
                        "people": h["registrations_count"] or 0, "themes": [t["name"] for t in h["themes"]], "by": h.get("organization_name") or ""})
        page += 1
        time.sleep(0.4)
    if not total:
        raise RuntimeError("Devpost returned no hackathons")
    for h in out:
        h["score"] = fit_score(h)
    return sorted(out, key=lambda h: -h["score"])


def warnings(h):
    """Things to check by hand. Devpost does not let bots read the rules, so eligibility is never confirmed here."""
    w = []
    if h["prize"] >= 25000 and h["people"] < 500:
        w.append("Big prize, few people: check how much is cash and how much is software credits")
    if re.search(r"\bpartner", h["title"], re.I):
        w.append("May be for the sponsor's partners only")
    if re.search(r"student|campus|university|college|high school|neighborhood", h["title"], re.I):
        w.append("May be for students or a local community")
    return w


def superteam():
    d = get("https://superteam.fun/api/listings/", context="all", tab="all", status="open").json()
    if not isinstance(d, list):
        raise RuntimeError("Superteam format changed")
    out = []
    for x in d:
        end = datetime.fromisoformat(x["deadline"].replace("Z", "+00:00")).date()
        amount = x.get("rewardAmount") or 0
        if x.get("status") != "OPEN" or amount < 500 or (end - date.today()).days < 3:
            continue
        out.append({"id": f"st-{x['id']}", "title": x["title"], "url": f"https://superteam.fun/earn/listing/{x['slug']}",
                    "prize": amount, "token": x.get("token", ""), "end": end, "people": (x.get("_count") or {}).get("Submission", 0),
                    "type": x.get("type", ""), "by": (x.get("sponsor") or {}).get("name", "")})
    return sorted(out, key=lambda h: -h["prize"])


def ethglobal():
    t = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", get("https://ethglobal.com/events").text)
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t)))
    m = re.search(r"\bUpcoming\b(.*?)\bPast\b", t)
    if not m:
        raise RuntimeError("ETHGlobal page changed")
    online = [p.strip() for p in m.group(1).split("Apply to Attend") if re.search(r"\bOnline\b", p)]
    return [{"id": "eth-" + re.sub(r"\W+", "-", p.lower())[:60], "title": p[:140], "url": "https://ethglobal.com/events"} for p in online]


def render(dev, st, eth, seen, errors):
    e = html.escape
    new = lambda h: '<b style="color:#15803d">NEW</b> ' if h["id"] not in seen else ""
    days = lambda h: f"{h['end']:%d %b} ({(h['end'] - date.today()).days} days left)"
    p = ['<html><body style="font-family:Arial,sans-serif;max-width:680px;color:#111">', "<h2>Hackathons this week</h2>",
         "<p>One at a time. Before you register, check in the rules: open to Nigeria, open to individuals, cash prize, new or existing projects.</p>"]
    if errors:
        p.append('<p style="background:#fef3c7;padding:8px">Not checked this week: ' + e("; ".join(errors)) + "</p>")
    p.append("<h3>AI hackathons (Devpost)</h3>")
    for h in dev:
        p.append(f'<p>{new(h)}<a href="{e(h["url"])}"><b>{e(h["title"])}</b></a><br>${h["prize"]:,} in prizes, due {days(h)}, {h["people"]:,} signed up<br>'
                 f'<span style="color:#555">{e(", ".join(h["themes"]))}</span><br><a href="{e(h["url"].rstrip("/"))}/rules">Read the rules</a>'
                 + (f'<br><span style="color:#92400e">{e(". ".join(h["notes"]))}.</span>' if h["notes"] else "") + "</p>")
    if not dev:
        p.append("<p>Nothing that fits.</p>")
    p.append("<h3>Web3 contests and bounties (Superteam Earn)</h3>")
    for h in st:
        p.append(f'<p>{new(h)}<a href="{e(h["url"])}"><b>{e(h["title"])}</b></a><br>{h["prize"]:,} {e(h["token"])}, due {days(h)}, {h["people"]} entries, by {e(h["by"])}'
                 + (f'<br><span style="color:#92400e">{e(h["by"])} may limit this to its own country.</span>' if re.match(r"Superteam (?!Nigeria|Earn)\w+", h["by"]) else "") + "</p>")
    if not st:
        p.append("<p>Nothing open that pays 500 or more.</p>")
    p.append("<h3>ETHGlobal, online only</h3>")
    p += [f'<p>{new(h)}<a href="{h["url"]}">{e(h["title"])}</a></p>' for h in eth] or ["<p>No online event announced.</p>"]
    p.append('<h3>10-minute check by hand</h3><p>These do not allow bots: <a href="https://dorahacks.io/hackathon">DoraHacks</a>, '
             '<a href="https://devfolio.co/hackathons">Devfolio</a>. Also look at <a href="https://superteam.fun/earn">Superteam Nigeria listings</a> and <a href="https://colosseum.com">Colosseum</a> (Solana).</p></body></html>')
    return "\n".join(p)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--dry-run", action="store_true"); a = ap.parse_args()
    seen = set(json.loads(SEEN.read_text(encoding="utf-8"))) if SEEN.exists() else set()
    got, errors = {}, []
    for name, fn in (("Devpost", devpost), ("Superteam", superteam), ("ETHGlobal", ethglobal)):
        try:
            got[name] = fn(); print(f"{name}: {len(got[name])}")
        except Exception as ex:                              # one broken site must not stop the others
            got[name] = []; errors.append(name); print(f"{name} FAILED: {type(ex).__name__}: {ex}")
    if len(errors) == 3:
        sys.exit("All sources failed")
    dev = [h for h in got["Devpost"] if h["score"] >= 4][:MAX_SHOWN]
    for h in dev:
        h["notes"] = warnings(h)
        print(f"  {h['score']:>5} {h['title'][:60]} | {'; '.join(h['notes'])}")
    st, eth = got["Superteam"][:6], got["ETHGlobal"]
    body = render(dev, st, eth, seen, errors)
    shown = [h["id"] for h in dev + st + eth]
    fresh = sum(i not in seen for i in shown)
    if a.dry_run:
        (HERE / "hackathons_preview.html").write_text(body, encoding="utf-8"); print(f"preview written, {fresh} new"); return
    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"[Hackathons] {fresh} new, {len(shown)} worth a look"
    msg["From"], msg["To"] = os.environ["GMAIL_USER"], os.environ["RECIPIENT_EMAIL"]
    msg.attach(MIMEText(body, "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:   # a failure here must fail the run
        s.login(os.environ["GMAIL_USER"], os.environ["GMAIL_APP_PASSWORD"])
        s.sendmail(msg["From"], msg["To"], msg.as_string())
    SEEN.write_text(json.dumps(sorted(seen | set(shown)), indent=0), encoding="utf-8")
    print("[Email] sent")


if __name__ == "__main__":
    main()
