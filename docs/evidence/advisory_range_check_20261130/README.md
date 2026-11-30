# Evidence: affected-version range of GHSA-5f3j-px8j-54xj (2026-11-30)

Question: which published versions of the `nautilus-compass` package on PyPI actually ship the two affected
routes (`/v1/v14/recall`, `/v1/v14/ingest_obs`) of `compass_http_v09.py`, and do those routes check a token?

Method: `pypi_version_scan.py` reads the PyPI JSON index, downloads the wheel of each version given on the
command line, opens `nautilus_compass/compass_http_v09.py` inside the wheel and lists its routes. Nothing in
the wheels is executed.

    python -I pypi_version_scan.py pypi.json . 1.0.0 1.1.0 1.2.1 1.2.2 1.6.0 1.6.1 1.6.2 1.6.3 2.0.0 2.0.1 2.0.2 2.1.0 2.2.0 2.3.0 3.0.0 3.0.1 3.1.1 3.1.2 3.2.0 3.3.0 3.3.1 3.3.2

Result (2026-11-30):

| PyPI versions | Routes in the shipped module | State of the two routes |
|---|---|---|
| 1.0.0, 1.1.0, 1.2.1, 1.2.2, 1.6.0, 1.6.1, 1.6.2, 1.6.3, 2.0.0, 2.0.1, 2.0.2, 2.1.0, 2.2.0 (13 versions; 1.2.1 and 1.2.2 are yanked) | not present (module is 1018 lines, 20 routes) | not affected |
| 2.3.0, 3.0.0, 3.0.1 (3 versions) | present | both take `X-Tenant-ID` / `X-User-ID` from the caller, no token |
| 3.1.1, 3.1.2, 3.2.0, 3.3.0 (4 versions) | present | `ingest_obs` requires a Bearer JWT since 2026-08-30 but still joins the caller's `project` value into the path; `recall` has no token check |
| 3.3.1, 3.3.2 | present | both routes require a Bearer JWT; project comes only from the server-side mapping |

Notes:

- PyPI has no 1.0.1; the first version is 1.0.0. All 22 version keys on PyPI have files, so the table above covers every published version.
- In the repository the routes entered `compass_http_v09.py` in commit `65b5f219` (2026-06-20); the first release tag containing them is `v2.3.0` (2026-06-24).
- The wrong lower bound "1.0.1" in the first draft came from `SERVER_VERSION = "1.0.1"` at the top of `compass_http_v09.py`, which is the HTTP server module's own label, not the package version.

`advisory_text_check.py` compared the advisory description stored on GitHub with the text emailed to the
reporter for approval: 23 lines, identical after removing Markdown heading marks, backticks, bold marks and
the quotes around code-formatted tokens.

Corrected range published in the advisory: `>= 2.3.0, <= 3.3.0`, patched in 3.3.1.
