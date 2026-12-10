# Hermes: an AI backlink outreach agent

![tests](https://github.com/AtisamElahi/hermes-backlink-outreach/actions/workflows/tests.yml/badge.svg) ![python](https://img.shields.io/badge/python-3.10%2B-blue) ![deps](https://img.shields.io/badge/dependencies-none-brightgreen) ![license](https://img.shields.io/badge/license-MIT-lightgrey)

Hermes is a [Claude Code](https://claude.com/claude-code) agent that does the whole link-building outreach job for an SEO agency:

1. Finds sites that should link to a client.
2. Checks that each one is worth pitching.
3. Finds the real published contact and verifies the address exists.
4. Writes a personal pitch and two follow-ups based on the prospect's own page.
5. Sends **only what a human approved**, watches for replies, and confirms the link went live.

I built it to run outreach for my agency's clients. This public version has the real agent and tools, plus a fictional demo client.

## Why it's built this way

Cold outreach goes wrong in predictable ways: spammy volume, guessed email addresses, pitching the same site twice, following up after someone replied, and paying for links without knowing it. Hermes is designed so those can't happen:

| Risk | What Hermes does |
|---|---|
| Sending without a human check | Only rows a person set to `APPROVED` can be sent. Dry run is the default. |
| Burning a new mailbox | Daily cap (hard max 25) and a random 60 to 150 second gap between sends |
| Following up after a reply | Checks the inbox by IMAP before **every** follow-up. Any reply stops the sequence. |
| Pitching the same site twice | Never pitches a site already in that client's ledger, or a site emailed for **any** client in the last 90 days |
| Emailing people who said no | Global suppression list. Opt-out line in every first email. |
| Guessed or scraped contacts | Uses only addresses the site publishes, checked by SMTP without sending |
| Paid links by accident | Free placements only. Paid offers are flagged `PAID-ASK` for a human to decide. |

These limits are written into `send_outreach.py`, so the agent can't turn them off with a command-line option. They're covered by tests.

## How a run works

```mermaid
flowchart LR
    A[Client profile +<br/>linkable assets] --> B[Prospect<br/>link gaps · AI-cited pages ·<br/>resource pages · unlinked mentions]
    B --> C[Qualify<br/>traffic · relevance ·<br/>free? already links?]
    C --> D[find_contacts.py<br/>published emails only]
    D --> E[verify_emails.py<br/>SMTP check, nothing sent]
    E --> F[Draft pitch +<br/>2 follow-ups → review.md]
    F --> G{Human<br/>approves}
    G -->|approved ids| H[send_outreach.py<br/>dry run → --send]
    H --> I[--replies<br/>stop on reply]
    I --> J[check_links.py<br/>LIVE dofollow / nofollow / GONE]
```

The **agent** (`agent/hermes-backlink-outreach.md`) does the judgment work: research, qualifying prospects and writing the emails. The **tools** do the work that has to be exactly right every time: parsing contacts, verifying addresses, sending, and keeping the ledger.

## What's in the repo

```
agent/hermes-backlink-outreach.md   the agent: rules, prospecting playbook, email style
tools/find_contacts.py              published-contact finder (mailto, [at]/[dot], HTML entities, Cloudflare-protected emails)
tools/verify_emails.py              SMTP existence check via Reacher, cached 60 days
tools/send_outreach.py              approved-only sender with caps, follow-ups and IMAP reply detection
tools/check_links.py                confirms won links are live and reads rel (dofollow/nofollow/sponsored)
examples/maplestreetplumbing.example/   a full fictional run: profile, assets, ledger, review sheet
tests/                              contact parsing + send safety rails
```

There are no dependencies: everything uses only Python's standard library.

## Try the demo (nothing is sent)

```bash
git clone <this repo> && cd hermes-backlink-outreach
mkdir -p clients && cp -r examples/maplestreetplumbing.example clients/
python3 tools/send_outreach.py maplestreetplumbing.example
```
```
DRY RUN: 2 due, 0 sent today, cap 10, sending 2
would send FUP1  MSP-0002 -> editor@citylandlords.example | Re: Frozen pipes step for your winter checklist
would send FIRST MSP-0003 -> lee@renterhelp.example | Burst pipe steps for renters
```

The demo ledger has 5 rows with different statuses. The dry run queues the approved pitch and the follow-up that's due. It skips the draft, the won link and the paid ask. Open `examples/.../runs/2026-12-01/review.md` to see the review sheet a person approves from.

## Use it for real

1. Copy `agent/hermes-backlink-outreach.md` into `~/.claude/agents/`.
2. Download the [Reacher CLI](https://github.com/reacherhq/check-if-email-exists/releases) (tested with v0.11.12) into `tools/bin/`, or set `REACHER_BIN` to where you saved it. It needs outbound port 25.
3. Copy `.env.example` to `.env` and add the sending mailbox details (Gmail/Workspace app password). Start a new mailbox at 5 to 10 emails a day.
4. Add your clients' own domains to `config/never_fetch.txt`.
5. In Claude Code, say **"run Hermes for yourclient.com"**. Then review, approve by id, and say "send".

`clients/` and `.env` are in `.gitignore`, so real prospect data and credentials stay on your machine.

## Tests

```bash
python3 -m unittest discover tests -v
```

The tests cover:

- **Contact parsing:** mailto links, `[at]`/`[dot]`, HTML entities, Cloudflare-protected emails, junk filtering, and picking the editor's address over sales.
- **The sender in a dry run against a temporary ledger.** These tests check that the sender:
  - skips suppressed and invalid addresses;
  - enforces the 90-day rule across clients;
  - never sends drafts;
  - sends follow-ups on schedule;
  - changes nothing during a dry run.

## License

MIT. The email check uses [Reacher](https://github.com/reacherhq/check-if-email-exists), which is not included; see its own license.
