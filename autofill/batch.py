"""Open many applications at once and fill in basic details. Never submits."""

import re
from pathlib import Path

from playwright.sync_api import sync_playwright

PROFILE_DIR = Path(__file__).resolve().parent.parent / "private" / "browser_profile"

# Someone else's details, or fields that only look like ours
SKIP = re.compile(
    r"refer|emergency|manager|supervisor|employer|company|recruiter|preferred|middle|"
    r"extension|country.?code|password|search|high school|parent|spouse", re.I)

FIELDS = [
    ("email", re.compile(r"e-?mail", re.I)),
    ("phone", re.compile(r"phone|mobile", re.I)),
    ("linkedin_url", re.compile(r"linked.?in", re.I)),
    ("github_url", re.compile(r"git.?hub", re.I)),
    ("portfolio_url", re.compile(r"portfolio|personal (web)?site|^\W*website", re.I)),
    ("first_name", re.compile(r"first.?name|given.?name|\bfname\b", re.I)),
    ("last_name", re.compile(r"last.?name|family.?name|surname|\blname\b", re.I)),
    ("full_name", re.compile(r"full.?name|(^|\s)name\W*($|\s)", re.I)),
    ("gpa", re.compile(r"\bgpa\b", re.I)),
    ("university", re.compile(r"university|college|school.?name|^\W*school\W*$", re.I)),
]

DESCRIBE = """e => [e.labels && [...e.labels].map(l => l.innerText).join(' '),
  e.getAttribute('aria-label'),
  (e.getAttribute('aria-labelledby') || '').split(/\\s+/).filter(Boolean)
    .map(i => (document.getElementById(i) || {}).innerText || '').join(' '),
  e.placeholder, e.name, e.id].filter(Boolean).join(' | ')"""


def fill_page(page, profile: dict) -> list:
    """Fill empty, recognised fields in every frame. Returns what was filled."""
    values = dict(profile)
    values["full_name"] = f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip()
    done = []
    for frame in page.frames:
        try:
            inputs = frame.locator(
                "input[type=text], input[type=email], input[type=tel], input[type=url], input:not([type])"
            ).all()
        except Exception:
            continue
        for el in inputs:
            try:
                if not el.is_visible() or not el.is_editable() or el.input_value():
                    continue
                if el.get_attribute("role") == "combobox":
                    continue  # dropdowns need a real choice
                desc = el.evaluate(DESCRIBE)
                if len(desc) > 160 or SKIP.search(desc):
                    continue  # long text is a question for the applicant
                key = next((k for k, pat in FIELDS if pat.search(desc)), None)
                if key and values.get(key):
                    el.fill(str(values[key]), timeout=3000)
                    done.append(key)
            except Exception:
                continue
        done += _attach_resume(frame, profile.get("resume_path", ""))
    return done


def _attach_resume(frame, resume: str) -> list:
    if not resume or not Path(resume).is_file():
        return []
    try:
        files = frame.locator("input[type=file]").all()
        for el in files:
            desc = el.evaluate(DESCRIBE)
            if re.search(r"cover|transcript|photo", desc, re.I):
                continue
            if not re.search(r"resume|\bcv\b", desc, re.I) and len(files) > 1:
                continue
            if el.evaluate("e => e.files.length"):
                return []
            el.set_input_files(resume, timeout=5000)
            return ["resume"]
    except Exception:
        pass
    return []


def run_batch(jobs: list, config: dict, headless: bool = False, profile_dir: Path = PROFILE_DIR):
    """jobs: dicts with id, title, company, url."""
    profile_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        opts = dict(user_data_dir=str(profile_dir), headless=headless, no_viewport=True)
        try:
            ctx = p.chromium.launch_persistent_context(channel="chrome", **opts)
        except Exception:
            ctx = p.chromium.launch_persistent_context(**opts)
        try:
            for job in jobs:
                page = ctx.new_page()
                try:
                    page.goto(job["url"], timeout=30000, wait_until="domcontentloaded")
                    print(f"  opened #{job['id']} {job['company']}")
                except Exception as e:
                    print(f"  #{job['id']} {job['company']} did not load: {str(e).splitlines()[0][:90]}")
            ctx.pages[-1].wait_for_timeout(3000)

            while True:
                print("\nFilling empty fields in every open tab...")
                for page in ctx.pages:
                    if page.url == "about:blank":
                        continue
                    try:
                        filled = fill_page(page, config["profile"])
                        print(f"  {page.title()[:55]}: {', '.join(filled) if filled else 'nothing to fill yet'}")
                    except Exception as e:
                        print(f"  tab skipped: {str(e).splitlines()[0][:80]}")
                print("\nIn the browser: click Apply or sign in where needed, answer the questions, and submit.")
                if input("Press Enter to fill again after moving to a new page, or type q when done: ").strip().lower() == "q":
                    break
        finally:
            ctx.close()
