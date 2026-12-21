# Data Removal add-on

## Configuration
- Identity: full_name, aliases, email, address (optional), city, state
  (default MN), zip, phone (optional).
- **date_of_birth (optional):** stored ONLY in this add-on's options on your
  Home Assistant server (/data). It is never in the repo. It is sent ONLY to
  a broker whose form/letter requires it (form field present, or a
  needs_dob request you approve). Leave blank to never send it; those
  brokers then land in WAITING-ON-YOU instead. There is no SSN field at all.
- Mail: smtp_* for sending letters (use an app password), imap_* (read-only)
  for reply classification.
- sends_per_day: paced batch size, default 15. Do not blast.
- dry_run: default true. Preview the next batch in the panel; flip to false
  only when the preview looks right.
- form_automation: default false. Enables headless Chromium form filling for
  people-search opt-out pages (one at a time; ~300-600MB RAM while running,
  image ~400MB). CAPTCHAs and perjury attestations are queued for you.
- capsolver_api_key: optional, empty = off. Paid third party; if set it
  would learn which brokers you target. Off is recommended (free-only).

## Safety
Confirm-clicks are domain-verified and queued, never auto-clicked.
Attestations, ID uploads and face verification are never automated.
Letters are requests under state privacy law, not legal advice; some
brokers are exempt or below statutory thresholds.

## Import existing tracker
Copy tracker.md to the add-on /data volume, then run:
`python3 /app/tools/import_tracker.py /data/tracker.md /data`
Status/dates import so nothing re-sends cold. Delete tracker.md after.

## Rollback / kill switch
Set dry_run true, or stop the add-on. State lives in /data/state.db.
