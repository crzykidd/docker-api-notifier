---
name: 2026-12-15-dns-overwrite-modes
status: completed        # pending | completed | failed
created: 2026-12-15
model: sonnet
completed: 2026-12-15
result: DNS_OVERWRITE implemented (dns_backends.decide, Technitium, health counters), tests and docs; uncommitted.
---

# Task: Add `DNS_OVERWRITE` = `all` | `owned` | `never` for every DNS backend

Prompt 2 of 3 for notifier **0.9.0**. Runs after
`prompts/done/2026-12-15-dns-backend-interface.md` (read its report section/result and
the code it produced first). Prompt 3 (Pi-hole) will reuse the decision logic you build
here, so keep it backend-neutral.

Today a `dockernotifier.dns.*` label can overwrite **any** CNAME in the zone, including
ones created by hand (backlog item 2 of the 2026-11-22 security review). Operators get
a choice; the default stays today's behaviour.

## Before you start

- Read `CLAUDE.md`, `docs/decisions.md` (top entries), the DNS backend module(s),
  `dns_backends.py` (or whatever prompt 1 named it), `health.py`, the DNS tests.
- **Local work only: do not commit, stage or push.**

## Working tree check

Prompt 1 left uncommitted changes on purpose; they are expected. Run
`git status --porcelain`; if anything *outside* prompt 1's reported file list is dirty
in files you need, list it and stop. `prompts/2026-12-15-*` files are exempt.

## Semantics (agreed with the operator)

`DNS_OVERWRITE`, host-level (one value for every backend), case-insensitive:

| Mode | No record at the name | Already our target (and TTL) | Different target, ours | Different target / other record, not ours |
|---|---|---|---|---|
| `all` (default, unset) | create | no-op | replace | replace — exactly today's behaviour |
| `owned` | create | no-op | replace | **skip + warn** |
| `never` | create | no-op | **skip + warn** | **skip + warn** |

- **Unrecognised value → warn loudly at startup and use `never`** (safety setting: a
  typo must not silently mean "overwrite everything").
- **Ownership — Technitium:** the existing CNAME's comment starts with
  `Added by docker-api-notifier`. (Pi-hole's rule comes in prompt 3: the current target
  ends in `.<docker_domain>`. Design the shared helper so a backend supplies an
  `owned` bool per existing record.)
- **Other record types at the name** (A, AAAA, …): count as "not ours". In `owned`/
  `never` → skip + warn. In `all` → today's behaviour (send the add; Technitium may
  reject it, which is recorded as an error as now).
- **Fail closed.** In `owned`/`never`, if the lookup fails (connection error, non-200,
  `status != "ok"`, odd payload), do **not** write: log, and record a DNS error for that
  backend. In `all`, keep today's fall-through (failed lookup → add with
  `overwrite=true`).
- **Technitium write flags.** `all`, or replacing a record we own → `overwrite=true` as
  today. Creating where nothing exists in `owned`/`never` → `overwrite=false` (so a
  record created between lookup and add is not clobbered; treat Technitium's
  "already exists" style error as a conflict skip, not a failure — check the actual
  message Technitium returns and match it loosely; if you can't determine it, treat
  any `status != "ok"` on that path as an error and note it in your report).
- **A skip is not an error.** Log a warning once per container start naming the record,
  the backend, and where it currently points; do not call `record_error`. Add a
  `skipped_conflicts` counter (and `last_skipped_at`) per backend in `/healthz`
  `dns.backends.<name>`, summed in the `dns` roll-up.
- Log the active mode once at startup.

## What to do

1. Implement a small backend-neutral decision function, e.g.
   `decide(mode, existing_records, wanted_target, wanted_ttl) -> create|noop|replace|skip`,
   where each existing record carries type, target, ttl, owned. Use it from the
   Technitium backend (extend its lookup to return the needed fields including the
   comment and non-CNAME records at the name).
2. Tests: the full mode × situation table above for the decision function; Technitium
   integration through faked HTTP for each mode (create, no-op, replace owned, skip
   unowned, skip non-CNAME, lookup failure fail-closed vs fall-through, overwrite flag
   values, race "already exists" handling); env parsing (unset, each value, case, typo
   → `never` + warning); `/healthz` counters.
3. Run ruff, pytest, both compose configs (commands in `prompts/startnewsession.md`).
   All green.

## Conventions to honor

- CHANGELOG `[Unreleased]` **Added**: `DNS_OVERWRITE` with the three modes, default
  unchanged; note that `never` also stops records from following a stack that moves
  hosts. **Security** may be the better category for the `owned` protection — use your
  judgement, one entry.
- README: env table row, a short "Overwrite modes" subsection with the table, the
  Technitium ownership rule (comment), the move-hosts caveat for `never`, the
  fail-closed note.
- PRD: §4 config and the DNS behaviour section; revision-history row.
- `docs/decisions.md`: three modes instead of a bool (a literal `false` would break
  stack moves), typo → `never`, fail-closed in `owned`/`never`, skips aren't errors.
- Update `prompts/startnewsession.md` backlog item 2 only if trivially accurate to do so
  (mark it "addressed in 0.9.0 by `DNS_OVERWRITE=owned`"); otherwise leave it.

## When done

1. Update this file's frontmatter (`status`, `completed`, `result`).
2. `mv` (plain, not `git mv`) this file to `prompts/done/` or `prompts/failed/`.
3. Record non-obvious decisions in `docs/decisions.md`.
4. **Do not commit, stage or push.** Report: files changed, tests, lint/compose results,
   deviations, proposed commit message (`feat: ...`).
