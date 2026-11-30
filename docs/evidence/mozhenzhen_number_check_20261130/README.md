# Evidence scripts: number check of the partner's draft review (2026-11-30)

As-run scripts for `docs/outreach/MOZHENZHEN_NUMBER_CHECK_20261130.md`. Standard library only, Python 3.11+.
Run them with `python -I <script>` from this directory; they only read files and, where noted, call the
partner's public read-only endpoint. The partner's draft text, downloaded pages and full outputs are not
stored here: the draft was unpublished material sent for review.

| Script | What it does | Inputs |
|---|---|---|
| `html_text_extract.py` | Visible text or links of a saved HTML page (`text`, `links`, `grep`) | saved `.html` |
| `mzz_mcp_probe.py` | `initialize`, `tools/list` and a list of `tools/call` against the public MCP endpoint; saves raw responses | endpoint, out dir, calls JSON |
| `mzz_draft_check.py` | Three tiers: arithmetic inside the draft; draft vs model pages vs endpoint; provider rows vs pages | draft text, models dir, endpoint responses |
| `mzz_model_sellers.py` | Pass rates of the draft's provider tables vs the seller list on each model's HTML page | draft text, models dir, endpoint responses |
| `mzz_table_check.py` | Recomputes the percentages in the partner's published statistics table | `verification-methodology.md` |
| `sitemap_stats.py` | Unique report and provider pages per month from saved sitemap files | saved sitemap files |

Order used on 2026-11-30:

1. `mzz_mcp_probe.py <endpoint> <out> calls.json` with 13 `compare_model_prices` calls, one per model (`limit: 1`), in the order the models appear in the draft. The response's `source_url` gives each model's slug.
2. Fetch `/models/{slug}.md` and `/models/{slug}` for the 13 slugs, one request per second.
3. `mzz_draft_check.py draft.txt models_dir endpoint_dir`, then `mzz_model_sellers.py draft.txt models_dir endpoint_dir` (both read the 13 saved endpoint responses).
4. `mzz_table_check.py verification-methodology.md` on the file from the partner's public data repository.
5. `sitemap_stats.py sm_reports_ 5 sm_providers_ 3` on the saved sitemap files.

Result on 2026-11-30 (readings taken 21:20–21:25 China time): 469 statements inside the draft, 0 failures;
13 model pages and 13 endpoint responses agree with each other on every model; official prices identical in
all three places; one model shows 3 fewer reports than the draft; seller counts differ between the model
pages and the endpoint on every model (pages higher by 3.7%–8.7%); 20 of 80 provider rows were visible on
public pages and all 20 agree. Details in the outreach record linked above.
