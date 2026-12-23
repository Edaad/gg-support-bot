# Contract-sent ETH/BNB deposits: design v5

**Status:** built for shadow mode on branch `claude/quicknode-contract-sent-eth`. It is off until `QUICKNODE_NATIVE_FINDS=1` is set. A chain posts real credits only once it is listed in `QUICKNODE_NATIVE_POST_CHAINS`.

On Ethereum a QuickNode Stream can also report these txs within minutes; see [QUICKNODE_TRACE_STREAM.md](../QUICKNODE_TRACE_STREAM.md).

**What's built:**
- Migration `0037`.
- The poller (`native_poller.py`), the trace parser (`native_trace.py`) and the find verifier (`native_verifier.py`).
- Block-time pricing.
- The `via_contract` attribution gates.
- The native-row index and the index-violation hold on the hint path.

**Deviations from this doc:**
- **No advisory lock.** The single-transaction compare-and-set on the checkpoint makes a concurrent run a no-op.
- **No `legacy_duplicate` column.** Production has no duplicate native rows, so it isn't needed.
- **The tracked-sender rule moved to the find verifier** (source B), not the poller.
- **Any second inflow, dust included, in the same block holds the find.**

**Not built yet, needed before posting:**
- the staff "credit held item" and re-queue commands
- the daily digest
- the daily reconciliation

**Live dry run (2026-12-04):**
- The poller and verifier ran against real Base blocks 65794312–65794712, through QuickNode and `mainnet.base.org`, with a throwaway DB.
- It traced only block 65794512 and found the missed tx with delta 24956950000000000 wei.
- Source B confirmed it, and it was priced at $39.99 at block time, in shadow.

**Review history** (each round was an independent adversarial review):

| Version | Date | Verdict |
|---|---|---|
| v1 | 2026-12-03 | Not safe |
| v2 | 2026-12-04 | Safe with 3 critical and 6 high fixes |
| v3 | 2026-12-04 | Safe with 2 critical and 5 high fixes |
| v4 | 2026-12-04 | Safe with 2 critical and 5 high fixes |

v5 adds the v4 fixes. The user capped reviews at two more rounds, so **v5 has not been reviewed.** Have someone re-check §3 (split validation) and §2.9 (the advance transaction) during code review.

## Problem

On Ethereum, Base and BSC, the verifier only sees native coin sent directly (`tx.value` with `tx.to` = our wallet) and ERC-20 `Transfer` logs. Native coin that reaches our wallet through an internal call, such as an exchange batch payout, is invisible.

**Incident:** Base tx `0xf3f68e08…49ce`, block 65794512. It called `batchTransferETH` on `0x4b5c71…34f6` with a top-level value of 0 and no logs. 0.02495695 ETH reached the RT wallet and was missed.

## Invariants

1. **Two sources.** Two independent sources agree on every credited amount, including how it is split per tx. If in doubt, hold and alert. Never guess.
2. **One credit.** Exactly one credit per (chain, tx, wallet, asset, output). Both the key format and a native-row DB index enforce this.
3. **Hints only.** Webhook payloads are hints. Nothing in them is trusted.
4. **Codeless wallets.** Tracked wallets are codeless EOAs, checked every run on both sources. A codeless EOA's balance can only fall through a tx it signs, which bumps its nonce.
5. **No self-deposits.** A transfer between our own wallets is never a deposit.
6. **Per-tx credits only.** Nothing is ever credited from a block-level balance change. Every credit names a tx.

## 1. Existing hint path: unchanged, plus hardening

- Direct sends and token logs keep today's decoder and keys: `{tx}_native`, `{tx}_{logIndex}`, Bitcoin `{txid}_{vout}`. No trace call is ever on this path.
- Before ingest, check `crypto_payments.source_external_id` as well as `quicknode_transfers`.
- **Native-row index.** Add a partial unique index on `crypto_payments (chain, lower(transaction_hash), lower(to_address))`, covering only EVM native rows: `chain IN ('ethereum','base','bsc') AND token_symbol IN ('ETH','BNB') AND NOT is_test AND NOT legacy_duplicate`.
  - Token and Bitcoin rows aren't covered. Several logs or outputs to one wallet in one tx are legitimate separate credits.
  - `legacy_duplicate` is a new boolean. The migration flags known historical duplicates first, then builds the index.
  - Known duplicate: Bitcoin `b2e4d9df…6037` has two $698.92 rows (`543983` on Aug 14, `…_0` on Sep 5). That looks like a past double credit and should be reviewed with the club.
- **Index violations.** `ingest_crypto_payment` maps a native-index `IntegrityError` to a typed result. The verifier turns that into a **hold with an alert**, not a silent `PostFailed` retry (`crypto_payments.py:409-424`, `verifier.py:212-215`).
- **Test mode.** Test-mode posts use the key prefix `test:`, so a later real credit is never blocked by a test row.

## 2. Detection: the final-height wallet poller

It runs as its own scheduled job, separate from the hint verifier. One run per EVM chain about every 5 min. Each run uses one pinned DB connection holding a session advisory lock for the chain.

**State per chain:**

- `quicknode_poll_checkpoints (chain, height, block_hash, processed_at)`. One row per processed `H₁`, keeping the last 1,000. `H₀` is the newest row.
- On first deploy it is seeded with the current final height. There is no backfill.

**Each run, per chain:**

1. **Reorg check.** Read the final height `H₁` (existing per-chain finality rule) and the canonical hash at `H₀` on Source A. If it doesn't match, walk back through the checkpoints to the newest one whose hash still matches, set `H₀` to it, and alert. Finds in the rewound range are handled in step 9.
2. **Code check.** For every tracked wallet, read `eth_getCode` at `H₁` on **both** A and B. If any wallet has code on either source, alert and **stall the chain**: no bisection and no advance until it's cleared. `H₀` is per chain, so per-wallet stalling isn't possible.
3. **Cross-check.** For each wallet, read `(balance, nonce)` at `H₀` and `H₁` on A, and at `H₁` on B. If A and B differ at `H₁`, don't advance. Alert if they still differ after 3 runs.
4. **Bisect.** Split `(H₀, H₁]` into single blocks where the pair changed. This works because a nonce never decreases. Equal nonces mean nothing went out, so equal balances then mean nothing came in either.
5. **Dust pruning.** In a sub-range where the nonce is unchanged, the balance increase is the total inflow. Skip the sub-range if that is below `floor_native`:
   - `floor_native = min($0.50 / max(feed prices), hard cap)`. The feed prices come from the two-feed `PriceBook`. The hard caps are 0.0003 ETH and 0.001 BNB.
   - If either feed is missing, don't prune.
   - Recursion into nonce-changed sub-ranges is bounded by how many txs we send ourselves.
6. **Trace.** For each changed block, fetch the block's tx list on **B** (`eth_getBlockByNumber` with full txs). Record a hint (`record_hints`) for every tx with `to == W` and `from` not tracked, **before tracing**. That recovers direct sends whose webhook was dropped even if the trace fails. Then run `debug_traceBlockByNumber` with `prestateTracer` and diffMode on A. It has its own 60 s timeout, separate from `_rpc`'s 15 s.
7. **Parse.** Normalise every key to lowercase `0x` hex. Map traces to txs by `txHash`, or by index when the counts are equal. A per-tx `{error}` entry is an ERROR.
   - W absent from both `pre` and `post`: delta 0.
   - W in both, with `balance` fields: delta = `post − pre`.
   - Anything else is an ERROR.
8. **Conservation and split checks.** If any of these fail, the block is **held** (§4):
   - Over all txs in the block, the sum of W's deltas plus Ethereum `withdrawals` to W equals `balance(N) − balance(N−1)` on A.
   - For every `to == W` tx in B's list, A's delta equals `tx.value`.
   - If any tx in the block has a `from` that is a tracked wallet and W's delta in that tx is nonzero, hold the block with `tracked_sender_same_block`.
9. **Create finds.** Each tx with a positive W delta that isn't `to == W` and isn't from a tracked wallet becomes a find.
   - Finds below `floor_native` are stored in state `dust` and get no Source B call. They don't count toward the cap.
   - If a block has more than 50 non-dust finds, hold it.
   - Finds are **upserted** on (chain, tx_hash, wallet):
     - An uncredited find whose block hash changed is reset to pending with the new hash.
     - A credited find whose block hash changed triggers an alert and is never re-credited.
   - **One DB transaction** on the pinned connection writes the checkpoints, hints, finds and held blocks. `record_hints` and the find writes take that connection's session. `H₀` advances by compare-and-set: insert the new checkpoint only if the newest checkpoint is still the one this run read.
10. **Untraceable blocks.** A block that can't be traced or parsed is retried each run. After **6 hours** of failures it is held, and `H₀` advances. The direct-send hints from step 6 have already been recorded at that point.

**New tables:**

- `quicknode_native_finds`: chain, tx_hash, wallet, block_number, block_hash, delta_a, state, reason, attempts, first_seen_at, next_check_at, claimed_at. Unique on (chain, tx_hash, wallet).
- `quicknode_held_blocks`: chain, block_number, block_hash, wallet, balance_delta, reason, state (`open` or `resolved`), resolved_by, resolved_at. Unique on (chain, block_hash, wallet).

## 3. Verifying a find

This is its own job. Claim finds with the largest delta first.

**Source B checks for block N.** Read W's balance and nonce at N−1 and N, plus N's hash and full tx list. Require all of:

1. B's block hash equals the find's block hash.
2. W's nonce is unchanged in N. Otherwise hold with `own_tx_same_block`.
3. No tx in N with a nonzero delta for W was sent from a tracked wallet. Same rule as §2.8.
4. Let `direct = Σ tx.value` over the `to == W` txs in B's list. Then `inflow = balance(N) − balance(N−1) − direct`. On Ethereum, also subtract withdrawals to W, as shown by B's block.
5. **Exactly one** find for W exists in block N, not counting `dust`, and its `delta_a == inflow`. Two or more internal inflows to W in one block hold with `multi_inflow_same_block`, because B can't confirm the split.
6. B's tx object for the find has `to != W` and a `from` that isn't tracked. If B shows `to == W`, close the find as `direct_send` and record a hint.
7. B must serve state at N−1. A pruned-state or missing-state error holds immediately, keeping the error code; `_rpc` keeps codes.

When a second trace-capable provider is configured for the chain, its per-tx diff must also equal `delta_a`. That lets the multi-inflow case be credited instead of held.

**Credit.**

- Key `{tx}_native_{W}`, with W lowercase.
- First refuse if any of these already exist: `{tx}_native` or `{tx}_native_{W}` in `quicknode_transfers` or `crypto_payments`, or a native-index hit.
- Store `from_address = tx.from` and `via_contract = true`.

**Pricing.** Finds use their own pricing step, not `_handle_transfer`'s spot price and 30-minute stale hold (`verifier.py:166-176`):

- Take the price at block time from both feeds' historical endpoints, applying the existing disagreement rule and the lower price.
- If either feed is missing, hold with `price_unavailable`.
- Then apply the $1 minimum and post through `ingest_crypto_payment`.

## 4. Holds and staff actions

- **Never credit a block delta.** A held block is resolved by staff into `(tx, W, amount)` lines.
  - Each line's tx must be in that block on B, and must not be `to == W` (those go through the hint path).
  - Each line posts under `{tx}_native_{W}`, with the same refusals as §3.
  - The sum of the lines can't exceed `balance_delta − direct`.
  - The block then becomes `resolved`. A later rewind or retrace that finds the same tx hits the existing key and alerts instead of crediting.
- **Credit held find.** Posts the find under its own key. If the find was held before Source B checks passed (for example `own_tx_same_block`), its amount is shown as **"A-only, unverified"**, and staff must confirm it in an explorer before crediting.
- **Re-queue a find.** Resets `first_seen_at` and refuses if any credit exists for the key.
- **Daily digest** in Slack of open held finds and held blocks.
- **Daily reconciliation per wallet, alert only.** On B, take the balance change over the day for wallets whose nonce didn't change. Compare it with the native credits, holds and dust finds in that span. Alert on any gap above $1.
- **Incident.** Credit the incident tx with "credit held find", or by hand plus a `quicknode_transfers` row keyed `0xf3f6…_native_0xc50b01caa68ecb657807b198e1c3360fac3cba96` in state `manual`.
  - That row is native, so the native index covers it.
  - The first `H₀` is set after it, so the poller never revisits it.

## 5. Attribution

`via_contract` is a persisted `crypto_payments` column, set before `candidates_for_payment` runs.

- Gate it at `identity_kwargs_for_payment` (`payment_bind_candidates.py:473`).
- All three writers refuse via-contract or empty identities:
  - `_upsert_wallet_binding` (`crypto_payments.py:659`)
  - `upsert_candidate_on_bind` (`payment_bind_candidates.py:270`)
  - the staff bind action (`notification/bind_actions.py:346-351`). It must look up the payment's `via_contract` before writing.
- Auto-bind stays off.

## 6. Rollout

1. Hint-path hardening, the `legacy_duplicate` flag, the native index, and the index-violation hold. Review the Bitcoin duplicate.
2. Poller and find verifier, shadow only, on all three chains. Shadow writes use `test:` keys.
3. Turn on posting per chain once one real contract-sent deposit has matched in shadow.

## 7. Tests (real-chain fixtures)

**Incident and basic credits**

- The incident tx credits once. With the manual row present, it's a duplicate.
- A direct send in a traced block gets exactly one credit, through the hint path.
- A direct send whose webhook was dropped is credited once, through the step-6 hint, even when the trace fails.
- USDC by log plus ETH internally, in one tx: each is credited once.

**Our own wallets**

- GTO → RT, directly or through a contract: no find. The block is held as `tracked_sender_same_block` if needed.

**Split and multi-inflow**

- A direct send and an internal send in one block, with A's deltas swapped: held by the step 8 `tx.value` check.
- Two internal inflows to W in one block: held as `multi_inflow_same_block`.
- A batch to RT and GTO in one tx: two finds, each the only inflow in its wallet's block, so two credits.

**Index**

- Two USDT logs to W in one tx, and two BTC outputs to W: both credited, because the index doesn't cover them.
- A native index violation: a hold with an alert, not a retry loop.

**Held blocks and reorgs**

- A held block containing a direct send: staff can't resolve the direct send's amount through the block. A later rewind re-finds the tx and alerts instead of crediting.
- A reorg with a pending find: it resets to the new hash. A reorg deeper than 64 blocks: walk back through the checkpoints.
- A and B disagree on balance at H₁: no advance, and an alert after 3 runs.

**Dust and pricing**

- A wrong-low price on one feed: the floor uses the max price and the hard cap, so no real deposit is pruned.
- 51 dust sends plus one real deposit: the dust doesn't count toward the cap, and the real deposit is credited.
- A find verified 2 hours late is priced at block time.

**Attribution**

- A via-contract payment bound by staff through `bind_actions`: no bind history is written.

**Parsing and outages**

- Malformed traces: an error entry, checksummed keys, a count mismatch, W only in `pre`.
- A sender with nonce 0 and a type-4 sender both parse.
- A trace outage of under 6 hours: no holds. After 6 hours: held, and the chain advances.
- Every trace source down: token deposits are still credited.

## Test results (2026-12-04)

**Q2, Source B state history.** Each node was asked for a wallet's balance at a past block.

| Endpoint | 10 min back | 1 h back | 1 day back | Limit |
|---|---|---|---|---|
| `ethereum-rpc.publicnode.com` (current ETH default) | ok | needs token | needs token | 64 to 127 blocks (~13 to 25 min) |
| `bsc-dataseed.bnbchain.org` (current BSC default) | `missing trie node` | no | no | none |
| `bsc-rpc.publicnode.com` | ok | ok | needs token | 5,000 to 20,000 blocks (~1 to 4 h) |
| `mainnet.base.org` (current Base default) | ok | ok | ok | archive |
| `base-rpc.publicnode.com` | ok | ok | ok | archive |

What changes:
- **BSC.** The current default can't serve as Source B, so switch it to `bsc-rpc.publicnode.com` or an archive endpoint. Today's hint path is unaffected, because it doesn't read past state.
- **Ethereum.** publicnode keeps less than 25 minutes of history. That's fine while the poller keeps up (12 confirmations plus a 5-minute interval is about 25 blocks back). After an outage longer than about 20 minutes, finds would hold with the pruned-state error. Get a free personal publicnode token, or use another archive endpoint.

**Q3, historical prices.**
- **Coinbase:** `api.exchange.coinbase.com/products/{ETH,BNB}-USD/candles?granularity=60` returns 1-minute candles for both coins, with no key needed.
- **CoinGecko:** `coins/{ethereum,binancecoin}/market_chart/range` without a key returns 5-minute points for windows under a day old. A 10-minute window from a day ago came back empty, because data that old is hourly. Query ±1 h around the block time and take the nearest point. If that point is more than 1 h away, hold with `price_unavailable`.

**Q4, legacy row format.**
- **Format:** EVM rows use the same chain names (`ethereum`, `base`, `bsc`), lowercase `0x` hashes, and symbols ETH/BNB. Older rows store `to_address` checksummed while QuickNode rows store it lowercase, so the index must use `lower(...)`, as specified.
- **Duplicates:** no duplicate native rows exist today, so the native index can be built without a `legacy_duplicate` flag. The flag is only needed if the index is ever widened. The Bitcoin duplicate is outside the index.

**Q5, connection pooling.** No pgbouncer. The Procfile has no pgbouncer wrapper, and `DATABASE_URL` connects straight to Postgres on port 5432. Session advisory locks on a pinned connection work.

**Q1, QuickNode tracing.** Supported on all three chains. `prestateTracer` with `diffMode` works for both `debug_traceTransaction` and `debug_traceBlockByNumber`.

| Test | Result |
|---|---|
| Incident tx, Base, `debug_traceTransaction` | ok in 0.3 s. W is in `pre` and `post`. Delta = 24956950000000000 wei = 0.02495695 ETH exactly. |
| Incident block 65794512, Base | ok: 17 txs, 0.77 MB, 0.2 s. W's delta is attributed to tx `0xf3f68e08…`, matching the single-tx trace. |
| Busy recent block, Base | 286 txs, 10.8 MB, 0.8 s |
| Busy recent block, Ethereum | 430 txs, 12.4 MB, 1.0 s |
| Busy recent block, BSC | 155 txs, 7.4 MB, 0.7 s |

- Every result carries `txHash`, so traces map to txs by hash.
- None of the test blocks had per-tx `error` entries.
- All address keys are lowercase.

Output shape, which the parser must handle (§2.7):

- **Pre-existing accounts.** An account that was empty before the tx appears in `post` only, with no `pre` entry. This happened on Ethereum, BSC and Base.
  - Our wallets hold balances, so they always appear in `pre`. The rule "W in `post` only means ERROR, then hold" stays. It can only trigger on a wallet with a zero balance.
- **Nonces.** Many `pre` entries omit `nonce`, which means 0. Read a missing nonce as 0.

Cost: blocks are about 1 s and at most about 12 MB, which is fine for the few blocks per day where a wallet changes. The credit cost of `debug_trace*` calls isn't in the API response. Check it on the QuickNode dashboard's usage page after the first shadow day.

## Open questions

1. **Trace credit cost.** What does `debug_traceBlockByNumber` / `debug_traceTransaction` cost in QuickNode credits? Check on the dashboard during shadow.
2. **Source B endpoints.** Which nodes to use, based on the test results above:
   - **BSC:** replace the default `bsc-dataseed`.
   - **Ethereum:** add a personal publicnode token or another archive node, to cover outages of more than 20 minutes.
