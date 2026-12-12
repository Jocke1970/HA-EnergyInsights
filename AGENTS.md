# AGENTS.md — Energy Insights

Read docs/ROADMAP.md and docs/HANDOFF.md before changes. Inspect actual code and git state; historical PROJECT_STATUS.md is not authoritative for current versions.

## Workflow
- Work on dev (or a task branch targeting dev). Never install dev in Home Assistant.
- CI must pass before promotion dev → beta. Runtime tests use HACS prereleases only. Main is stable; do not promote or publish without maintainer approval.
- Calendar versions YYYY.MM.PATCHbN; synchronize manifest, const.py, card and loader. Manifest bump last. Do not bump for documentation or unfinished work.
- Run python -m unittest discover -s tests -v, Python compilation, JSON validation and node --check on both frontend modules. Report failures and untested runtime behavior.
- Keep changes small, reviewable, and update roadmap/handoff with verified results.

## Architecture
- Python owns calculations; JS renders. English internal keys, Swedish/English translations. Compact premium card, collapsed detail sections; preserve existing behavior and version diagnostics.
- Legacy external cost sensors remain supported. New cost engine opt-in; avoid double counting. Unknown is not zero.
- Independent dated retail/grid/billing schedules; preserve historic tariffs and finalized costs. Decimal monetary inputs, explicit units/VAT basis.
- Separate tenant meter boundary from billing agreement. Pool passes through reference meter but is not separately measured: no pool-specific cost estimate or deduction. Fixed-fee allocations explicit; no inferred whole-property demand charges.
- Persistent user data outside HACS-managed custom_components. Prefer HA config entry/Store where appropriate. CSV migration coordinated with HA_Garaget, actual live CSV authoritative; never overwrite it with repository sample.
- No secrets or personal billing data in commits. No destructive live HA actions.
