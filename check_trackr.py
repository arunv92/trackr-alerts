"""
Checks Trackr's UK Finance spring week tracker and emails you when a
programme newly opens. Designed to run on GitHub Actions on a schedule.

State (which programmes were already open) lives in state.json in the repo.
"""

import json
import os
import smtplib
import ssl
import sys
import urllib.request
from datetime import date, datetime
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

URL = "https://app.the-trackr.com/uk-finance/spring-weeks"
STATE_FILE = Path(__file__).parent / "state.json"
LONDON = ZoneInfo("Europe/London")

# Runs inside the page. Section header rows have a single cell; data rows
# have many. Programme cell can contain a badge count on a second line, so
# only the first line is kept.
EXTRACT_JS = """
() => {
  const rows = [...document.querySelectorAll('table tbody tr')];
  const out = [];
  let section = '';
  for (const r of rows) {
    const cells = [...r.children].filter(c => c.tagName === 'TD');
    if (cells.length <= 1) { section = (r.innerText || '').trim(); continue; }
    const t = i => (cells[i]?.innerText || '').trim().replace(/\\s+/g, ' ');
    const a = cells[2]?.querySelector('a');
    out.push({
      section,
      company: t(1),
      programme: (cells[2]?.innerText || '').trim().split('\\n')[0].trim(),
      eligibility: t(3),
      opening: t(4),
      closing: t(5),
      link: a ? a.href : ''
    });
  }
  return out;
}
"""


def scrape():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(URL, wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_selector("table tbody tr td", timeout=60_000)
        page.wait_for_timeout(3000)  # let the full table render
        rows = page.evaluate(EXTRACT_JS)
        browser.close()
    return rows


def parse_date(s):
    try:
        return datetime.strptime(s.strip(), "%d %b %y").date()
    except ValueError:
        return None


def is_open(row, today):
    opening = parse_date(row["opening"])
    closing = parse_date(row["closing"])
    if not opening or opening > today:
        return False
    return closing is None or closing >= today


def key(row):
    return f'{row["company"]} | {row["programme"]}'


def send_email(subject, body):
    host = os.environ["SMTP_HOST"]
    port = int(os.environ.get("SMTP_PORT", "465"))
    user = os.environ["SMTP_USER"]
    password = os.environ["SMTP_PASS"]
    to = os.environ["EMAIL_TO"]

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = to
    msg.set_content(body)

    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx) as s:
            s.login(user, password)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port) as s:
            s.starttls(context=ctx)
            s.login(user, password)
            s.send_message(msg)


def send_push(title, message, click=None, tags="briefcase", priority=5):
    """Phone notification via ntfy.sh. Topic comes from the NTFY_TOPIC secret."""
    topic = os.environ["NTFY_TOPIC"]
    payload = {"topic": topic, "title": title[:250], "message": message[:3900], "tags": [tags], "priority": priority}
    if click:
        payload["click"] = click
    req = urllib.request.Request(
        "https://ntfy.sh/",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    urllib.request.urlopen(req, timeout=30).read()


def notify(subject, body, rows):
    """Push to phone if NTFY_TOPIC is set; also email if SMTP secrets are set."""
    if os.environ.get("NTFY_TOPIC"):
        if len(rows) <= 5:
            # One notification per programme, tapping it opens the apply page.
            for r in rows:
                send_push(
                    f'{r["company"]}: spring week open',
                    f'{r["programme"]}\nCloses: {r["closing"] or "not listed"}',
                    click=r["link"] or URL,
                )
        else:
            send_push(subject, body, click=URL)
    if os.environ.get("SMTP_HOST"):
        send_email(subject, body)
    if not os.environ.get("NTFY_TOPIC") and not os.environ.get("SMTP_HOST"):
        sys.exit("No NTFY_TOPIC or SMTP secrets set, nowhere to send alerts.")


def describe(row):
    lines = [f'{row["company"]}: {row["programme"]}']
    if row["eligibility"]:
        lines.append(f'  Eligibility: {row["eligibility"]}')
    lines.append(f'  Opened: {row["opening"] or "?"}   Closes: {row["closing"] or "not listed"}')
    lines.append(f'  Section: {row["section"]}')
    if row["link"]:
        lines.append(f'  Apply: {row["link"]}')
    return "\n".join(lines)


def main():
    today = datetime.now(LONDON).date()
    rows = scrape()

    # Fail loudly if the page structure changed, so GitHub emails you a failure.
    if len(rows) < 10:
        sys.exit(f"Only scraped {len(rows)} rows. Trackr page may have changed.")

    # Dedupe (promoted programmes also appear in their normal section).
    by_key = {}
    for r in rows:
        by_key.setdefault(key(r), r)

    open_now = {k for k, r in by_key.items() if is_open(r, today)}

    first_run = not STATE_FILE.exists()
    state = {} if first_run else json.loads(STATE_FILE.read_text())
    previously_open = set(state.get("open", []))

    newly_open = sorted(open_now - previously_open)
    footer = f"\n\nFull tracker: {URL}"

    if first_run:
        body = (
            "Your Trackr spring week alerts are live. You'll get an email "
            "whenever a programme opens.\n\nCurrently open:\n\n"
            + "\n\n".join(describe(by_key[k]) for k in sorted(open_now))
            + footer
        )
        summary = "\n".join(f'{by_key[k]["company"]}: {by_key[k]["programme"]} (closes {by_key[k]["closing"] or "?"})' for k in sorted(open_now))
        if os.environ.get("NTFY_TOPIC"):
            send_push(f"Trackr alerts live: {len(open_now)} open now", summary, click=URL, tags="white_check_mark", priority=3)
        if os.environ.get("SMTP_HOST"):
            send_email(f"Trackr alerts live: {len(open_now)} spring weeks open now", body)
        print("First run: baseline saved, confirmation sent.")
    elif newly_open:
        names = ", ".join(by_key[k]["company"] for k in newly_open)
        subject = f"New spring week open: {names}"
        if len(subject) > 120:
            subject = f"{len(newly_open)} new spring weeks open on Trackr"
        body = "\n\n".join(describe(by_key[k]) for k in newly_open) + footer
        notify(subject, body, [by_key[k] for k in newly_open])
        print(f"Notified {len(newly_open)} newly open programme(s): {names}")
    else:
        print(f"No new openings. {len(open_now)} open, {len(by_key)} tracked.")

    # Week stamp means the state file is committed at least weekly, which
    # stops GitHub disabling the schedule after 60 days of inactivity.
    new_state = {
        "open": sorted(open_now),
        "week": today.strftime("%G-W%V"),
    }
    STATE_FILE.write_text(json.dumps(new_state, indent=2) + "\n")


if __name__ == "__main__":
    main()
