# DejaVu Ops experimental GitHub release review

## Decision: NO-GO

The proposed **source-only** release no longer ships the affected Pillow dependency, but publication is not approved. It still requires owner-confirmed revocation/rotation, a clean publication history, and disposition of the redacted scanner alerts on the immutable candidate. This review did not create a commit, stage files, modify Git history, push, tag, change repository visibility, or contact credential providers.

## Pillow

- PyPI still lists **13.0.0** as the newest Pillow release; **CVE-2026-137940** had no fix in the advisory response. This is an **exclusion**, not an upstream patch.
- Removed Pillow and pytesseract from the default application and test requirements and the pinned backend snapshot. Removed unused presentation tooling from that snapshot because it reintroduced Pillow transitively. Removed native Tesseract from the default Docker recipe and made the OCR imports optional. Screen capture/OCR is outside the release scope and remains disabled by default. The explicitly unsupported [local OCR requirements](backend/requirements/screen-capture.txt) still list the affected dependency: do not install them for this release.
- A resolved default application graph and the revised backend lock both had **no known vulnerabilities reported** by pip-audit at review time. The resolved default graph contained neither OCR dependency. Fresh CPython 3.12.16 verification confirmed neither package installed and **370 backend tests passed** (14 warnings). This does not establish Docker image, OS dependency, or production readiness.

## Media and credential checks

| Surface | Result |
| --- | --- |
| Screenshots | OCR processed **13** screenshots locally; no sampled text matched credential or credential-assignment patterns or the historical-value set. |
| Pitch presentation | Scanned **61** ZIP entries, including slide XML, and locally OCR-processed **7** embedded raster images. No historical matches or OCR credential flags. |
| Pitch video | Inspected raw bytes and stream metadata; OCR processed **126** one-second sampled frames locally. No OCR credential flags or historical matches. The audio stream was **not transcribed**; sub-second or illegible on-screen text is not cleared. All screenshots and pitch binaries are excluded from the proposed source inventory. |
| Reachable local Git history | Redacted Gitleaks reported **21 alerts** across available local refs, including historical environment files and test fixtures. This is not a count of distinct valid secrets. Remote-only refs, caches, forks, releases, and CI artifacts were not queried. |
| Proposed release tree | Redacted Gitleaks reported **12 alerts**: ten in credential-redaction tests, one on the sample configuration, and one in the embedding service. The exact historical-value sweep found **zero** matches in candidate bytes. Do not treat nonmatching detector alerts as release-cleared until reviewed; no blanket scanner exceptions were added. |
| Ignored files | Retained exact historical material for the notification, review, and Hindsight credential families. Ignored files are not a backup or a clean credential store. Do not deploy or publish them; replace local copies only after owner rotation. |

Neither OCR text nor credential values were printed or uploaded. OCR is a bounded check, not media clearance.

## Exact publication inventory and Git state

[PUBLICATION_INVENTORY.md](PUBLICATION_INVENTORY.md) identifies **224 source files**. Every SHA-256 was checked against both the current source and the scanned scratch copy. This proposal excludes all screenshot/pitch binaries, ignored data, generated artifacts, the unrelated root npm lock, and this review's own report and inventory. It proposes **no uploaded release assets**. The README no longer embeds withheld images. The inventory is a working-tree proposal, not the index or a release commit.

- **Index:** 145 existing entries scanned; zero exact historical-value matches. **14,267 staged changes, all deletions**, including the historical env path, dependency/vendor files, generated bundles, and bytecode. No staged additions or modifications and no unmerged paths.
- **Working tree:** 145 tracked files and 96 untracked files inspected at the final scan, before writing this report. Zero exact historical-value matches in either group. Untracked source is substantial: committing only the current index would omit it.
- **Ignored:** 22,218 working files inspected, including local environment/dependency data. None selected for publication. Exact-match counts are not a substitute for broad scanning.

## Owner rotation checklist

Confirm revocation in provider dashboards and rotate in this order. Do not try old values against real services as a verification shortcut.

1. **Supabase:** Rotate the legacy JWT signing secret/key set and retire the exposed legacy **service-role and anon** keys. Revoke the exposed modern **secret** key and replace the **publishable** key if retiring the old key set. Review access logs. The project URL is an identifier, not a credential.
2. **Gemini / Google Cloud:** Revoke the exposed Gemini API key, create a restricted replacement if needed, and review usage and billing.
3. **Hindsight:** Revoke the API key, replace with a narrowly scoped credential if needed, and review the memory bank.
4. **Application:** Rotate `NOTIFICATION_SECRET` and `EXPERIENCE_REVIEW_SECRET`. Remove stale CI copies of the notification secret; the PR workflow no longer needs it. Set distinct operator/admin credentials and rotate them if previously shared, reused, or exposed.
5. **Slack:** The reviewed historical entries were categorized as placeholders, not confirmed live Slack credentials. Revoke bot/app tokens and rotate the signing secret if any real values were shared or logged elsewhere.

See [CREDENTIAL_ROTATION_GUIDE.md](CREDENTIAL_ROTATION_GUIDE.md) and [GIT_HISTORY_CLEANUP_GUIDE.md](GIT_HISTORY_CLEANUP_GUIDE.md). The lowest-risk path is a **new repository with only the approved source inventory**, not reuse of the current branch history. If reusing the same repository is required, first rotate, preserve a restricted backup, and verify a separately approved disposable-mirror rewrite before anyone considers a remote update.
