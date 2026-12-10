#!/usr/bin/env python3
"""Check that won links are live: fetches each link_url in outreach.csv and looks for a link to the client.

Usage: python3 tools/check_links.py <client-domain>
Updates link_status to: LIVE dofollow | LIVE nofollow | LIVE sponsored/ugc | GONE | PAGE DOWN
"""
import re, sys, urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from send_outreach import read_rows, write_rows, HOME  # noqa: E402
from find_contacts import HEADERS  # noqa: E402


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    client = sys.argv[1]
    path = HOME / "clients" / client / "outreach.csv"
    rows = read_rows(path)
    dom = re.escape(client.removeprefix("www."))
    for r in rows:
        if not r["link_url"]:
            continue
        try:
            req = urllib.request.Request(r["link_url"], headers=HEADERS)
            page = urllib.request.urlopen(req, timeout=15).read(2_000_000).decode("utf-8", "ignore")
        except Exception:
            r["link_status"] = f"PAGE DOWN {datetime.now():%Y-%m-%d}"
            print(f"PAGE DOWN  {r['link_url']}")
            continue
        tags = re.findall(r"<a\b[^>]*href=[\"'][^\"']*" + dom + r"[^\"']*[\"'][^>]*>", page, re.I)
        if not tags:
            status = "GONE"
        else:
            rel = " ".join(re.findall(r"rel=[\"']([^\"']+)", " ".join(tags), re.I)).lower()
            status = "LIVE " + ("sponsored/ugc" if ("sponsored" in rel or "ugc" in rel) else "nofollow" if "nofollow" in rel else "dofollow")
        r["link_status"] = f"{status} {datetime.now():%Y-%m-%d}"
        print(f"{status:18} {r['site']:35} {r['link_url']}")
    write_rows(path, rows)


if __name__ == "__main__":
    main()
