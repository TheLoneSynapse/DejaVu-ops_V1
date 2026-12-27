# Release readiness — 1.0.0a1 candidate

**Working tree only. No release is authorized.** The independent maturity baseline is **62/100**. Phase 7 changes and verification limits are recorded in [FINAL_REMEDIATION_REPORT.md](FINAL_REMEDIATION_REPORT.md); no new maturity score is claimed.

| Target | Decision | Remaining gate |
| --- | --- | --- |
| Local experimental use | APPROVED for isolated synthetic use | One trusted workspace on loopback, one backend process, fresh scratch state, no providers or real credentials; leave image ingestion disabled. |
| GitHub experimental distribution | CONDITIONALLY APPROVED, blocked now | Owner rotation and exposure review, clearance of release assets, clean immutable candidate, and successful CI on that exact candidate. The default dependency sets exclude the affected OCR stack. OCR remains unsupported until Pillow ships a verified fix; that does not close the server access gaps. |
| PyPI experimental publication | BLOCKED | SDK-only version is `1.0.0a1`; owner must approve candidate content, credential containment and support claims. Verify the release build and consumer matrix in clean environments. The wheel is not an application server or a standalone benchmark-data distribution. |
| Production deployment | REJECTED | Multi-principal/resource authorization, applied and tested SQL migrations, complete dependency and image verification, production secrets/egress policy, tested recoverability and on-call readiness. |

The version candidate is not a tag or published package. Repository tools and the application require a source checkout. The pinned Python image dependency graph, Docker runtime, remote service contracts, full media clearance, and hosted CI cannot be inferred from local unit tests or a successful frontend build.
