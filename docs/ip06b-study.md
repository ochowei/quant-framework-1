# IP-06B: descriptive federal debt study

## Fixed question and acceptance (before acquisition)

For the official U.S. Treasury Debt to the Penny dataset, describe the change in reported total public debt across January 2024 and verify the daily accounting identity: total public debt = debt held by the public + intragovernmental holdings.

This is a minimal real-data, descriptive platform validation, not a trading strategy, investment recommendation, forecast, or VOO performance study. No training/test split, benchmark, transaction costs or portfolio metrics apply. The study does not assert historical intraday availability or absence of revisions; point-in-time status is unverified.

- Provider: U.S. Department of the Treasury, Bureau of the Fiscal Service. Dataset: https://fiscaldata.treasury.gov/datasets/debt-to-the-penny/
- API: https://fiscaldata.treasury.gov/api-documentation/ (License and Authorization explicitly permits copying, adaptation and redistribution for commercial/noncommercial use; attribute source).
- Fixed query: JSON; record_date >= 2024-01-01 and <= 2024-01-31, sorted ascending; four fields record_date, debt_held_public_amt, intragov_hold_amt, tot_pub_debt_out_amt; page size 100. Verify metadata total-count equals returned count and no further page. Preserve exact response bytes before processing. Record acquisition UTC, source, SHA-256, actual first/last dates.
- Record date is the provider's published date, exact time/revisions unknown. Monetary fields are USD, not price observations; no price adjustment.
- Reject empty, malformed, duplicate, unordered, out-of-range records, missing/nonfinite/negative amounts and fractions of a cent. Do not fill absent days. Report observation count and gaps. Cross-check first/last record dates with requested range and list missing weekdays (holidays not automatically counted as data errors).
- Output deterministic JSON with date range, count, first/last total, net change, min/max total, count of identity violations and daily observations. Compute in integer cents with exact decimal parsing. Acceptance: all identities equal exactly, independent Decimal calculation of summary and daily identity agrees exactly; synthetic known answers and invalid inputs tested. Record exact commands, environment, code commit, input and result hashes.
- Only after program and Snapshot manifest merge, execute from the fixed merged commit against exact bytes; result index requires separate PR. Independent reproduction is IP-06C. No success claim before actual execution. Preserve raw source and results; small public data may be tracked after license review.
