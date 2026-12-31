# Card paper bot

Watches Collector Crypt listings and records what it would buy and sell. It has no wallet and cannot place orders.

## Set up

1. In **Settings > Pages**, set **Source** to **GitHub Actions**.
2. In the **Actions** tab, open **Paper bot** and tap **Run workflow**.
3. When it finishes, open the web address shown on the run.

It then runs about once an hour. Results are kept on the `bot-data` branch; delete that branch to start over.

## The two tests

Both start with their own pretend $500 and buy only graded cards that sell often: several sales of the exact card and grade in 30 days, from at least 3 different copies, with one in the last week.

- **Low risk:** steady prices, small buys, aims for the typical sale price.
- **High risk:** prices that swing, bigger buys, aims for the high end of recent sales.

## eBay check

Before any pretend buy, the bot looks up recent eBay sales through [CompsAPI](https://compsapi.com). It needs at least 3 matching sales in 30 days and uses the lower of the eBay and Collector Crypt values. Without a key it does not buy.

Get a free key, then add it in **Settings > Secrets and variables > Actions** as `COMPSAPI_KEY`. Never put it in a file.

## Population

Each pretend buy shows its grader's population on the dashboard, plus the other of PSA and CGC when Collector Crypt has a copy of the same version. The counts come from Collector Crypt's card data and can be weeks old, so each shows its date.

## Alerts

Each pretend buy or sale is posted to the **Card bot alerts** issue, and GitHub notifies you. Choose email or phone alerts in your GitHub notification settings. Do not delete that issue; mute it to stop alerts.

## Fanatics deals

`charizard.py` checks Fanatics Collect Buy Now twice a day, after 8 AM and 8 PM Eastern, for graded cards:

- Charizard from 2016 or earlier, over $20
- Dragon Ball Fusion World, Gundam TCG, Riftbound, and One Piece (Luffy or Nami), between $10 and $100

It posts to the **Fanatics deal alerts** issue when a price is at least 25% and $5 under recent real sales of the same card and grade. It checks past Fanatics Collect sales first (adding the 20% premium to auction prices), then eBay, and uses the lower value. It skips a card when a better-graded copy costs about the same. It never buys. Edit `WATCHES` in the file to change what it looks for.

It needs two secrets: `CRAWLORA_KEY` for Fanatics listings and sales, and `COMPSAPI_KEY` for eBay sales. The free CompsAPI plan is shared: 88 lookups a month for this, 10 for the paper bot.

## Watch list

`watch_cards.json` lists specific graded cards to watch. Each scan searches eBay Buy It Now for all of them, and refreshes Fanatics listings and past sales for a few in turn. A match at 25% or more under its typical sale price is posted to the same alerts issue. A card needs at least 3 sales in the past year before it can be judged.

## eBay deals (off until approved)

`ebay.py` checks eBay Buy It Now for the same cards, through eBay's official Browse API. eBay must approve you for live use first. Then add your production keys as the secrets `EBAY_CLIENT_ID` and `EBAY_CLIENT_SECRET`, and it starts with the next scan. It only looks at graded cards from US sellers with at least 100 ratings and 98% positive feedback, and counts listed shipping in the price.

## eBay sold prices

`sales_pool.py` uses two free services in order: CompsAPI (`COMPSAPI_KEY`, 100 lookups a month) and Trawl (`TRAWL_KEY`, 250 credits a month). When one runs out or is down, the bots switch to the other by themselves. Both allowances reset on the 1st at midnight UTC, and the bots go back to the first one then.

## Settings

Edit `config.json`. `min_margin` of 0.08 means 8% profit after fees. `bot.py` lists every setting.

## Tax records

`tax-<year>.csv` lists each sale and `unsold-cards.csv` lists what is still held. Dates use Eastern time. Copies with full history are on the `tax-records` branch. These are pretend trades, so do not file them.

## Limits

- Prices come from real Collector Crypt sales on the public Solana ledger, including accepted offers. Sales on other sites are not included.
- Several cards bought in one transaction are skipped, because their prices cannot be separated.
- A pretend sale needs a real sale of a matching card at our price or more.
- Never put a wallet key or recovery phrase in this repository.

## CGC population and nearby grades

- `pop.py` runs weekly and refreshes CGC population counts older than 30 days, using CompSniper's free plan (secret `COMPSNIPER_KEY` or `COMPSNIPE_API`). `pop_cards.json` says which CGC report entries match each card, and `pop.json` holds the counts.
- Cards on the watch list with fewer than 3 sales also collect sales of the same card up to one grade higher or lower. These are shown for comparison and never used as the card's value or for alerts.
