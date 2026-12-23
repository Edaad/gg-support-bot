// QuickNode Streams filter: native coin that reached a club wallet inside a
// contract call (exchange batch payouts). Dataset: "Traces (trace_block)".
//
// Only tx hashes are sent. The bot treats them as hints, re-reads the block from
// two sources and works out the amount itself, so nothing here is trusted.
// Setup steps: docs/QUICKNODE_TRACE_STREAM.md

// Fill in before pasting: the EVM wallets from QUICKNODE_TRACKED_WALLETS.
const WALLETS = [
  "0xROUND_TABLE_AND_CREATOR_CLUB_WALLET",
  "0xCLUBGTO_WALLET",
];

function main(stream) {
  const wallets = new Set(WALLETS.map((w) => w.toLowerCase()));
  const lower = (v) => String(v || "").toLowerCase();
  const positive = (v) => /^0x0*[1-9a-f]/i.test(String(v || ""));
  const found = new Map();

  for (const block of stream.data || []) {
    for (const t of Array.isArray(block) ? block : [block]) {
      if (!t || !t.action || !t.transactionHash || t.error) continue;
      // An empty traceAddress is the transaction itself: a direct send, which the
      // existing webhook already reports.
      if (!t.traceAddress || t.traceAddress.length === 0) continue;
      const a = t.action;
      const isCall =
        t.type === "call" &&
        a.callType === "call" &&
        wallets.has(lower(a.to)) &&
        positive(a.value);
      const isSelfDestruct =
        t.type === "suicide" &&
        wallets.has(lower(a.refundAddress)) &&
        positive(a.balance);
      if (isCall || isSelfDestruct) found.set(t.transactionHash, t.blockNumber);
    }
  }
  if (found.size === 0) return null;
  return {
    hints: [...found].map(([transactionHash, blockNumber]) => ({
      transactionHash,
      blockNumber,
    })),
  };
}
