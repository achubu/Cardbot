# Card paper bot

Watches Collector Crypt listings and records what it would buy and sell. It has no wallet and cannot place orders.

## Set up

1. In **Settings > Pages**, set **Source** to **GitHub Actions**.
2. In the **Actions** tab, open **Paper bot** and tap **Run workflow**.
3. When it finishes, open the web address shown on the run.

It then runs about once an hour. Results are kept on the `bot-data` branch; delete that branch to start over.

## Settings

Edit `config.json`. `min_margin` of 0.12 means 12% profit after fees. `bot.py` lists every setting.

## Limits

- Prices come from real Collector Crypt sales on the public Solana ledger, including accepted offers. Sales on other sites are not included.
- Several cards bought in one transaction are skipped, because their prices cannot be separated.
- A pretend sale needs a real sale of a matching graded card at our price or more.
- Never put a wallet key in this repository.
