# Official Treasury Debt to the Penny snapshot

Source: U.S. Department of the Treasury, Bureau of the Fiscal Service, [Debt to the Penny](https://fiscaldata.treasury.gov/datasets/debt-to-the-penny/). [API license and authorization](https://fiscaldata.treasury.gov/api-documentation/) permits reuse and redistribution. Exact original API response (3938 bytes), acquired 2026-12-07T04:19:18Z, stored at data/2024-01.json, SHA-256 e6f74b163190525dc5b99634694c535f72bcfb12c8bb1cf78e35f2afb41af4b3. This is the official preserved copy; acquisition artifact 16028786789 is secondary evidence.

Query: https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/debt_to_penny?fields=record_date,debt_held_public_amt,intragov_hold_amt,tot_pub_debt_out_amt&filter=record_date:gte:2024-01-01,record_date:lte:2024-01-31&sort=record_date&page%5Bsize%5D=100&format=json

Record dates are publication dates; precise historical availability and revisions are unverified. No point-in-time forecasting claims. See the [fixed original study specification](https://github.com/ochowei/quant-framework-1/blob/61a2b8803c1b574c7dec925b575aef751dbfb76e/docs/ip06b-study.md) and the [reproduction Spec](../../specs/experiments/treasury-debt-reproduction.md).
