#!/usr/bin/env python3
"""Find published contact emails for prospect sites.

Reads only public pages a site publishes for contact (home, contact, about,
write-for-us, the prospect page itself). Max ~8 polite requests per site.

Usage:
  python3 tools/find_contacts.py <client-domain> <prospect-url> [<prospect-url> ...]
  python3 tools/find_contacts.py <client-domain> --csv clients/<domain>/prospects.csv
Writes/updates clients/<client>/contacts.json and prints one line per site.
"""
import csv, json, re, sys, time, html, urllib.request, urllib.parse, ssl
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
HEADERS = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "en-US,en;q=0.9"}
PATHS = ["", "contact", "contact-us", "about", "about-us", "write-for-us", "contribute", "advertise"]
# Domains this tool must never crawl (e.g. your own clients' sites, whose firewalls may ban
# your IP). One domain per line in config/never_fetch.txt; lines starting with # are ignored.
_NF = HOME / "config" / "never_fetch.txt"
NEVER_FETCH = {l.strip().lower() for l in (_NF.read_text().splitlines() if _NF.exists() else [])
               if l.strip() and not l.startswith("#")}
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
JUNK = re.compile(r"(\.png|\.jpg|\.jpeg|\.gif|\.webp|\.svg)$|example\.|sentry|wixpress|domain\.com|email\.com|yourname|@2x", re.I)
ROLE_RANK = ["editor", "editorial", "content", "marketing", "partnerships", "pr", "press", "hello", "info", "contact", "admin", "support", "office"]


def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=12, context=ssl.create_default_context()) as r:
            if "html" not in (r.headers.get("Content-Type") or ""):
                return None
            return r.read(800_000).decode("utf-8", "ignore")
    except Exception:
        return None


def deobfuscate(text):
    text = html.unescape(text)
    text = re.sub(r"\s*[\[\(]\s*at\s*[\]\)]\s*", "@", text, flags=re.I)
    text = re.sub(r"\s*[\[\(]\s*dot\s*[\]\)]\s*", ".", text, flags=re.I)
    return text


def decode_cfemail(hexstr):
    """Decode a Cloudflare-obfuscated email (data-cfemail / #email-protection-<hex>)."""
    try:
        key = int(hexstr[:2], 16)
        return "".join(chr(int(hexstr[i:i + 2], 16) ^ key) for i in range(2, len(hexstr), 2))
    except ValueError:
        return ""


def emails_in(page):
    found = {decode_cfemail(h).lower() for h in
             re.findall(r'(?:data-cfemail=["\']|email-protection#)([0-9a-fA-F]{6,})', page)}
    page = html.unescape(page)  # &#64; / &#109; style entity-encoded addresses
    found |= set(m.lower() for m in re.findall(r'mailto:([^"\'?>\s]+)', page, re.I))
    found |= set(m.lower() for m in EMAIL_RE.findall(deobfuscate(page)))
    found = {urllib.parse.unquote(e).strip(".") for e in found if e and not JUNK.search(e)}
    found = {e for e in found if EMAIL_RE.fullmatch(e)}  # drop JS fragments that only look like emails
    return {e for e in found if not e.split("@")[0].startswith(NEVER)}


def author_of(page):
    for pat in [r'<meta[^>]+name=["\']author["\'][^>]+content=["\']([^"\']+)',
                r'"author"\s*:\s*\{[^}]*"name"\s*:\s*"([^"]+)"',
                r'rel=["\']author["\'][^>]*>([^<]{3,60})<']:
        m = re.search(pat, page, re.I)
        if m:
            return html.unescape(m.group(1)).strip()
    return ""


LOW = ("advertis", "ads", "sales", "billing", "jobs", "career", "privacy", "legal", "abuse", "dmca", "webmaster", "accessibility", "investor", "media-kit")
NEVER = ("noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon", "postmaster", "unsubscribe")


def rank(email, site):
    local, _, dom = email.partition("@")
    same = site.endswith(dom) or dom.endswith(site)
    low = 1 if local.startswith(LOW) else 0  # advertising@/sales@ usually means a paid placement
    role = next((i for i, r in enumerate(ROLE_RANK) if local.startswith(r)), 50)
    personal = 0 if (role == 50 and not low) else 1
    return (0 if same else 1, low, personal, role)


def site_of(url):
    host = urllib.parse.urlparse(url if "://" in url else "https://" + url).hostname or ""
    return host.lower().removeprefix("www.")


def scan(url):
    site = site_of(url)
    if site in NEVER_FETCH or any(site.endswith("." + d) for d in NEVER_FETCH):
        return {"site": site, "skipped": "our client site, never fetched"}
    base = f"https://{site}/"
    found, author, forms, pages_read = set(), "", [], 0
    urls = ([url] if "://" in url and url.rstrip("/") != base.rstrip("/") else []) + [base + p for p in PATHS]
    for u in urls:
        page = fetch(u)
        time.sleep(1.0)
        if not page:
            continue
        pages_read += 1
        found |= emails_in(page)
        if u == url and not author:
            author = author_of(page)
        if re.search(r"<form[^>]+(contact|wpcf7|gform|wpforms)", page, re.I):
            forms.append(u)
        if len([e for e in found if e.endswith(site)]) >= 3:
            break
    ranked = sorted(found, key=lambda e: rank(e, site))
    return {"site": site, "page": url, "author": author, "emails": ranked[:6],
            "best": ranked[0] if ranked else "", "contact_forms": forms[:2], "pages_read": pages_read,
            "checked": time.strftime("%Y-%m-%d")}


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    client, rest = sys.argv[1], sys.argv[2:]
    out = HOME / "clients" / client / "contacts.json"
    if rest[0] == "--add":  # record an email found by hand (e.g. via WebFetch on a site that blocks scripts)
        if len(rest) < 3:
            sys.exit("usage: --add <page-url> <email> [author name]")
        db = json.loads(out.read_text()) if out.exists() else {}
        db[site_of(rest[1])] = {"site": site_of(rest[1]), "page": rest[1], "best": rest[2].lower(), "emails": [rest[2].lower()],
                                "author": " ".join(rest[3:]), "source": "manual (published on site)", "checked": time.strftime("%Y-%m-%d")}
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(db, indent=1))
        print(f"added  {site_of(rest[1])} {rest[2]}")
        return
    if rest[0] == "--csv":
        with open(rest[1], newline="") as f:
            rest = [r.get("page_url") or r.get("url") for r in csv.DictReader(f)]
    out.parent.mkdir(parents=True, exist_ok=True)
    db = json.loads(out.read_text()) if out.exists() else {}
    for url in [u for u in rest if u]:
        key = site_of(url)
        if key in db and db[key].get("best") and db[key].get("page") == url:
            print(f"cached  {key:40} {db[key]['best']}")
            continue
        res = scan(url)
        db[key] = res
        out.write_text(json.dumps(db, indent=1))
        if res.get("pages_read") == 0 and not res.get("skipped"):
            res["blocked"] = True
            out.write_text(json.dumps(db, indent=1))
            print(f"BLOCKED {key:40} site refuses scripts: read its contact/about page with WebFetch, then --add")
            continue
        print(f"{'found' if res.get('best') else 'NONE '}  {key:40} {res.get('best') or res.get('skipped') or ('form: ' + ','.join(res.get('contact_forms', [])) if res.get('contact_forms') else '-')}  author={res.get('author','')}")


if __name__ == "__main__":
    main()
