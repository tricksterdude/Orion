# Inter Variable (bundled locally)

- Source: https://github.com/rsms/inter/releases/tag/v4.1
- File: `web/InterVariable.woff2` from the `Inter-4.1.zip` release asset,
  renamed to `InterVariable.woff2` here. Only the upright (non-italic) weight
  axis is bundled; StreamGaffer's pages never use italic text.
- Licence: SIL Open Font License 1.1 — see `LICENSE.txt` in this folder
  (copied unchanged from the release).
- Why local, not a CDN/Google Fonts link: StreamGaffer must render correctly
  with no internet connection.

Packaging follow-up (not done yet — installer/packaging work is on hold
until the remaining players and fixes are in, per Richard's 2026-09-21
decision): when installer work resumes, this folder's `LICENSE.txt` needs to
be copied into the packaged build's `THIRD-PARTY-LICENSES` directory and
listed in `THIRD-PARTY-NOTICES.txt`, alongside the pip-dependency notices
`scripts/collect_third_party_licenses.py` already collects. That script only
scans `requirements.txt`; it does not see bundled static assets, so this
needs a small manual addition, not just a re-run.
