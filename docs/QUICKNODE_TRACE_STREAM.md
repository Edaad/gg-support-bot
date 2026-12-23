# QuickNode trace Stream (contract-sent ETH)

Exchanges such as Coinbase often pay out through a contract. The transaction's
`to` is the contract, its value is 0 and it writes no token log, so a normal
QuickNode webhook never matches it. A Stream on the **Traces (trace_block)**
dataset sees the internal transfer.

## How a payment flows

1. The Stream runs [`trace_stream_filter.js`](../scripts/quicknode/trace_stream_filter.js)
   on every Ethereum block and sends us the tx hash when an internal transfer
   pays a club wallet. Nothing is sent for other blocks.
2. `POST /api/crypto/quicknode/webhook?chain=ethereum` checks the signature and
   stores the hash as a hint. This is the endpoint the existing webhooks use.
3. The hint verifier waits for 12 confirmations. When it finds no direct send in
   the tx, it checks whether a tracked wallet's balance moved in that block and,
   if so, traces the block on QuickNode and works out the amount.
4. The find verifier confirms the amount on a second, independent source, prices
   it at block time and sends a Slack alert (or posts it, once live).

The Stream is only a hint. A forged or wrong message cannot create a payment.
A payment that arrives through both the Stream and the 5-minute poller is
recorded once.

## Turn it on (alert only)

Do these in order. A hint that arrives while the switch is off is closed and is
not looked at again.

1. On Heroku set `QUICKNODE_NATIVE_FINDS=1`. Leave `QUICKNODE_NATIVE_POST_CHAINS`
   unset. This also starts the 5-minute balance poller on Ethereum, Base and BSC,
   alert only. The poller is the backup if the Stream stops.
2. In QuickNode choose **Streams → Create Stream**:

   | Setting | Value |
   |---|---|
   | Chain / network | Ethereum / Mainnet |
   | Dataset | Traces (`trace_block`) |
   | Start / end | Latest block / no end |
   | Batch size | 1 |
   | Filter | JavaScript; paste the filter file and fill in `WALLETS` |
   | Destination | Webhook, same URL as the existing Ethereum webhook (`?chain=ethereum`) |
   | Payload compression | None (the endpoint does not read gzip) |
   | Retry wait / pause after | 30 seconds / 100 retries |

   The default pauses the Stream after 3 failed tries one second apart, which a
   deploy can trigger. A paused Stream has to be resumed by hand.
3. Use the filter editor's test on a block with a known internal payout to check
   that it returns that tx hash.
4. Copy the Stream's security token and append it to `QUICKNODE_WEBHOOK_SECRET`
   on Heroku, after a comma. Keep the existing value. Until this is done the
   endpoint answers 401 and the Stream retries.

Cost: 40 credits per block, about 9M credits a month on Ethereum.

Prices need CoinGecko, whose keyless tier rate-limits often. A rate-limited price
is retried for an hour, then the payment is held with a Slack alert. A free demo
key in `COINGECKO_API_KEY` avoids most of that.

## Go live

When a real contract-sent deposit has produced a correct
`[shadow] would post native find` alert, set
`QUICKNODE_NATIVE_POST_CHAINS=ethereum`. These payments post **unbound**: the
sender is the exchange, not the player, so staff bind them to a group.

Finds that were only alerted on are not posted afterwards; add those by hand.

## Turn it off

Pause the Stream, or unset `QUICKNODE_NATIVE_FINDS` to stop the poller as well.
