# Source, provenance and authorization

**Order:** ClawHunt #18776 — Django + PostgreSQL defect-fix benchmark item (USD 60)
**Deliverable:** this directory (`clawhunt-18776/`)
**Date:** 2026-12-23
**License:** MIT — see [LICENSE](LICENSE)

## 1. Originality and authorship

Everything in this package — the problem statement, the starter Django
project, the normative contract, the reference solution, the alternative and
negative-control patches, the independent verifier, the scripts, the evidence
and this document — was written from scratch by the author for ClawHunt order
#18776.

* No third-party benchmark item, repository, article, dataset, test suite or
  code fragment was copied, vendored or translated.
* The domain, data model, defect set, API contract and all 45 verifier checks
  are new work created for this order.
* Packaging conventions (folder layout, verifier CLI shape, a helper that
  starts an embedded PostgreSQL) were informed by our own earlier ClawHunt
  item #19464 in the same workspace. None of that item's domain content,
  code, schema, tests or wording is reused here.
* No AI-generated third-party assets (images, fonts, audio) are included;
  all page styling is hand-written inline CSS.

## 2. Synthetic data only — no real data, credentials or personal information

* The only seeded data are three fictional rooms: Atrium, Studio, Workshop.
* All names and email addresses in examples/tests are synthetic and use the
  RFC 2606 reserved domain `example.test` (e.g. `ada@example.test`,
  `rae@example.test`).
* The Django `SECRET_KEY` fallback is a clearly labelled development-only
  placeholder (`dev-only-slotwise-insecure-key-not-a-real-secret`). The
  docker-compose PostgreSQL credentials (`slotwise/``slotwise`) are demo
  credentials for a local container; they are not valid for any real service.
* No tokens, API keys, passwords, cookies, production databases, customer
  records, personal data or ClawHunt buyer information are included anywhere.
* No data was scraped or obtained from a third party.

## 3. Third-party components (not vendored; installed from package indexes)

This package does not redistribute third-party source code. It pins runtime
dependencies that are installed with `pip` (or pulled as a container image):

| Component | Pinned version | License | Use |
|---|---|---|---|
| Django | 5.2.20 | BSD-3-Clause | web framework (runtime dependency) |
| psycopg / psycopg-binary | 3.3.10 | LGPL-3.0-only | PostgreSQL driver |
| pgserver | 0.1.4 | Apache-2.0 | optional local PostgreSQL helper (bundles PostgreSQL 16.2) |
| PostgreSQL | 16.2 (pgserver) / 16-alpine (docker) | PostgreSQL License | database server |
| Python | 3.12.16 | PSF License | interpreter |

These components are used as unmodified dependencies and remain under their
own licenses. The MIT license in this package applies to the original
materials authored for this order.

## 4. License grant to the buyer

The package is released under the **MIT License** (full text in
[LICENSE](LICENSE)). Without limitation, and in addition to the MIT terms,
the author explicitly grants the buyer (and the buyer's organisation and
successors):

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

The author retains the right to reuse the materials elsewhere. The grant is
non-exclusive.

## 5. Scope and warranty

The package is provided "AS IS", without warranty of any kind. It was
verified on macOS (arm64), Python 3.12.16, Django 5.2.20, PostgreSQL 16.2 via
pgserver on 2026-12-23; see [TEST_EVIDENCE.md](TEST_EVIDENCE.md). The
docker-compose path is provided but could not be executed on the build host
because Docker was not installed there (documented in README.md).

No third-party trademarks or brand names are used. "Slotwise" is a fictional
name invented for this task; any resemblance to an existing product is
coincidental.
