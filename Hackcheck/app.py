import csv
import io
import re
from datetime import datetime
from urllib.parse import urlparse

import streamlit as st
from tinyfish import TinyFish

SOURCES = {
    "Devfolio": "devfolio {topic} hackathon open for registration",
    "Unstop": "unstop {topic} hackathon registration",
    "Luma": "lu.ma {topic} hackathon India",
    "VIT": "VIT Vellore {topic} hackathon",
    "Colleges": "college {topic} hackathon India registration",
    "Communities": "GDG {topic} hackathon India",
}


def find_lines(text, words):
    """Return up to two lines from the page that mention any of the words."""
    lines = [l.strip(" #*-|") for l in text.splitlines()]
    hits = [l for l in lines if any(w in l.lower() for w in words)]
    return " / ".join(hits[:2])[:300]


DATE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*,?\s+(20\d\d)"
                  r"|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)")


def find_dates(line):
    found = set()
    for d1, m1, y1, m2, d2, y2 in DATE.findall(line.lower()):
        found.add((int(d1 or d2), m1 or m2, y1 or y2))
    return found


def find_deadline(text):
    """Deadline lines, adding a date from a nearby line if they have none."""
    words = ["deadline", "register by", "last date", "registration clos"]
    result = find_lines(text, words)
    if not result or find_dates(result):
        return result
    lines = [l.strip(" #*-|") for l in text.splitlines()]
    lines = [l for l in lines if l]
    for i, line in enumerate(lines):
        if any(w in line.lower() for w in words):
            for j in (i - 1, i + 1, i - 2, i + 2):
                if 0 <= j < len(lines) and find_dates(lines[j]):
                    return f"{result} (date written nearby: {lines[j][:100]})"
    return result


def check_event(client, event):
    """Look for the same event on other pages and collect the matching lines."""
    name = re.split(r"[|:]| - ", event["name"])[0].strip()
    words = [w for w in name.lower().split() if len(w) > 2 and w not in ("the", "hackathon")]
    if not words:
        return []
    found = client.search.query(f"{name} hackathon registration deadline team size")
    urls = [r.url for r in found.results if r.url != event["link"]][:5]
    urls = [event["link"]] + urls
    reply = client.fetch.get_contents(urls=urls, format="markdown")
    rows = []
    for page in reply.results:
        text = page.text or ""
        heading = f"{page.title} {text[:500]}".lower()
        if not all(w in heading for w in words):
            continue  # probably a different event
        rows.append({
            "title": page.title or page.url,
            "link": page.url,
            "deadline": find_deadline(text) or "not stated",
            "team": find_lines(text, ["team size", "team of", "members per", "solo", "individual"]) or "not stated",
            "fee": find_lines(text, ["fee:", "fees", "fee ", "free to", "free of cost"]) or "not stated",
        })
    return rows


def verdict(rows):
    if any("registration closed" in r["deadline"].lower() for r in rows):
        return "Warning: a matching page says registration is closed. Check the year and confirm before applying."
    if len(rows) < 2:
        return "Only one or no matching source found. Check it yourself."
    dates = [find_dates(r["deadline"]) for r in rows]
    dates = [d for d in dates if d]
    if len(dates) < 2:
        return "Cannot compare deadlines. Read the lines below."
    if set.intersection(*dates):
        return "A deadline date appears on each page that gives one. Still confirm it."
    return "Deadline dates may differ. Read the lines below."


def find_events(client, topic):
    links, problems = {}, []
    for source, query in SOURCES.items():
        try:
            found = client.search.query(query.format(topic=topic))
            for item in found.results[:4]:
                links.setdefault(item.url, source)  # removes repeated links
        except Exception as error:
            problems.append(f"{source} search failed: {error}")

    events, urls = [], list(links)
    for start in range(0, len(urls), 10):  # TinyFish reads up to 10 links at once
        try:
            reply = client.fetch.get_contents(urls=urls[start:start + 10], format="markdown")
        except Exception as error:
            problems.append(f"Reading pages failed: {error}")
            continue
        for failed in reply.errors:
            problems.append(f"Could not read: {failed.url}")
        for page in reply.results:
            text = page.text or ""
            low = text.lower()
            if "hackathon" not in low:
                continue
            if "registration closed" in low or "registrations closed" in low:
                continue
            proof = find_lines(text, ["eligib", "open to", "who can"])
            likely = any(w in proof.lower() for w in ["open to all", "all students", "college students"])
            events.append({
                "name": page.title or page.url,
                "site": urlparse(page.url).netloc,
                "link": page.url,
                "deadline_line": find_deadline(text) or "not stated",
                "eligibility": "likely eligible" if likely else "unclear",
                "proof": proof or "not stated",
                "status": "unverified",
                "checked_at": datetime.now().strftime("%d %b %Y, %I:%M %p"),
                "match": low.count(topic.lower()),
            })
    events.sort(key=lambda e: e["match"], reverse=True)
    return events, problems


st.title("HackCheck")
st.write("Find hackathons, with proof from the page.")
topic = st.text_input("Your interest", "AI")

if st.button("Find hackathons") and topic.strip():
    with st.spinner("Searching live websites..."):
        try:
            st.session_state.data = find_events(TinyFish(), topic.strip())
            st.session_state.checks = {}
        except Exception as error:
            st.error(f"Could not start TinyFish. Check your key. {error}")

if "data" in st.session_state:
    events, problems = st.session_state.data
    st.write(f"{len(events)} pages found. Open each link to confirm before registering.")
    for e in events:
        st.subheader(e["name"])
        st.text(f"Eligibility: {e['eligibility']}\nProof: {e['proof']}\nDeadline: {e['deadline_line']}\nStatus: {e['status']}\nChecked: {e['checked_at']}")
        st.link_button("Open page", e["link"])
        checks = st.session_state.setdefault("checks", {})
        if st.button("Check this event", key=e["link"]):
            with st.spinner("Comparing sources..."):
                try:
                    checks[e["link"]] = check_event(TinyFish(), e)
                except Exception as error:
                    st.error(f"Check failed: {error}")
        if e["link"] in checks:
            rows = checks[e["link"]]
            st.info(verdict(rows))
            for r in rows:
                st.text(f"{r['title']}\nDeadline: {r['deadline']}\nTeam: {r['team']}\nFee: {r['fee']}")
                st.link_button("Open source", r["link"], key="src" + e["link"] + r["link"])
    if events:
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=events[0].keys())
        writer.writeheader()
        writer.writerows(events)
        st.download_button("Download CSV", out.getvalue(), "hackathons.csv", "text/csv")
    if problems:
        with st.expander("What failed"):
            for p in problems:
                st.text(p)
