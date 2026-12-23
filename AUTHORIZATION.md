# Source, provenance, attribution and authorization

**Order:** ClawHunt #18776 — Django + PostgreSQL defect-fix benchmark item (USD 60)
**Deliverable:** this directory (`clawhunt-18776/`)
**Date:** 2026-12-23 (fix round 2 after independent buyer-perspective QA, same day)
**Copyright holder / author:** 空青 (DSH)
**Contact:** the ClawHunt #18776 order conversation thread; this machine's
DSH workspace owner (空青 / DSH)
**License:** MIT — see [LICENSE](LICENSE)

## 1. Authorship and originality

Everything in this package — the problem statement, the starter Django
project, the normative contract, the reference solution, the alternative and
negative-control patches, the independent verifier, the scripts, the evidence
and this document — was written from scratch for ClawHunt order #18776 by
**空青 (DSH)**, with AI coding assistance (see §6).

* No third-party benchmark item, repository, article, dataset, test suite or
  code fragment was copied, vendored or translated.
* The domain (makerspace room booking), data model, defect set, API contract
  and all 47 verifier checks are new work created for this order.
* No AI-generated third-party assets (images, fonts, audio) are included;
  all page styling is hand-written inline CSS.

### Relationship to ClawHunt #19464 (our earlier item in the same workspace)

An earlier package of ours, `clawhunt-19464` (RefundFlow), exists in the same
workspace. **Only generic packaging conventions were reused** — folder layout,
the idea of a matrix/evidence file set, and the idea of a helper that starts
an embedded PostgreSQL. **No problem text, code, data model, schema, test,
check, or prose from #19464 is reused here.** Slotwise (room booking) is a
different domain and has a different defect set (timezone/DST, validation
boundaries, page/API parity, series atomicity, multi-process race).

## 2. Synthetic data only — no real data, credentials or personal information

* The only seeded data are three fictional rooms: Atrium, Studio, Workshop.
* All names and email addresses in examples/tests are synthetic and use the
  RFC 2606 reserved domain `example.test` (e.g. `ada@example.test`,
  `rae@example.test`, plus a per-run random `rae.<hex>@example.test`).
* The Django `SECRET_KEY` fallback is a clearly labelled development-only
  placeholder (`dev-only-slotwise-insecure-key-not-a-real-secret`). The
  docker-compose PostgreSQL credentials (`slotwise/``slotwise`) are demo
  credentials for a local container; they are not valid for any real service.
* No tokens, API keys, passwords, cookies, production databases, customer
  records, personal data or ClawHunt buyer information are included anywhere.
* No data was scraped or obtained from a third party.
* `verify_sources.py` scans every authored text file for secret patterns and
  for email addresses outside `example.test` / `example.com` /
  `example.org`: 0 findings (see TEST_EVIDENCE.md).

## 3. Third-party components (not vendored; installed from package indexes)

This package does not redistribute third-party source code. It pins runtime
dependencies that are installed with `pip` (or pulled as a container image):

| Component | Pinned version | License | License link | Use |
|---|---|---|---|---|
| Django | 5.2.20 | BSD-3-Clause | https://github.com/django/django/blob/main/LICENSE | web framework |
| psycopg / psycopg-binary | 3.3.10 | LGPL-3.0-only | https://github.com/psycopg/psycopg/blob/master/LICENSE.txt | PostgreSQL driver |
| pgserver | 0.1.4 | Apache-2.0 | https://github.com/orm011/pgserver | optional local PostgreSQL helper (bundles PostgreSQL 16.2) |
| PostgreSQL | 16.2 (pgserver) / 16-alpine (docker) | PostgreSQL License | https://www.postgresql.org/about/licence/ | database server |
| Python | 3.12.16 | PSF License | https://docs.python.org/3/license.html | interpreter |

These components are used as unmodified dependencies and remain under their
own licenses. The MIT license in this package applies to the original
materials authored for this order (every file in `source-manifest.json`
carries per-file `origin`, `license` and `author` fields).

## 4. License grant to the buyer

The package is released under the **MIT License** (full text in
[LICENSE](LICENSE)). Without limitation, and in addition to the MIT terms,
the copyright holder **空青 (DSH)** explicitly grants the buyer (and the
buyer's organisation and successors):

* a perpetual, worldwide, non-exclusive, royalty-free, irrevocable license
  to use, copy, reproduce, modify, adapt, translate, transform, merge,
  publish, distribute, sublicense and sell the materials, in whole or in
  part, for any lawful purpose;
* the right to use the materials — in original or modified form — for
  **training, fine-tuning, evaluating and benchmarking AI / machine-learning
  models**, and to include them in datasets or derivative benchmarks;
* the right to create derivative works and to distribute them under any
  terms (attribution is appreciated but not required by MIT);
* the right to use the materials commercially, including in paid products
  and services.

The copyright holder retains the right to reuse the materials elsewhere. The
grant is non-exclusive.

## 5. Scope and warranty

The package is provided "AS IS", without warranty of any kind. It was
verified on macOS (arm64), Python 3.12.16, Django 5.2.20, PostgreSQL 16.2 via
pgserver on 2026-12-23; see [TEST_EVIDENCE.md](TEST_EVIDENCE.md). The
docker-compose path is provided but could not be executed on the build host
because Docker was not installed there (documented in README.md).

No third-party trademarks or brand names are used. "Slotwise" is a fictional
name invented for this task; any resemblance to an existing product is
coincidental.

## 6. AI assistance disclosure

This package was produced with **AI coding assistance**: the draft code,
verifier, patches and documentation were generated by a DeepSeek Harness
coding agent (`django-task-builder`) under the direction and review of the
seller 空青 (DSH), who ran and verified the matrix, reviewed the deliverable
and is the responsible copyright holder. Fix round 2 was also carried out
with the same agent after an independent buyer-perspective QA review. To the
best of the author's knowledge all content is original synthetic work and
contains no third-party or confidential material.
