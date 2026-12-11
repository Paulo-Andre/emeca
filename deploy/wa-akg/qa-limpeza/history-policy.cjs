const assert = require("node:assert/strict");
const path = require("node:path");
const test = require("node:test");
const { createRequire } = require("node:module");

const overlay = path.resolve(process.argv[2]);
const { shouldProcessHistory, messagesForLocalHistory } = require(overlay);
const { proto } = createRequire(overlay)("@whiskeysockets/baileys");
const history = proto.HistorySync.HistorySyncType;
const now = Date.UTC(2026, 0, 1);
const day = 24 * 60 * 60 * 1000;
const recent = { key: { id: "recent" }, messageTimestamp: now / 1000 - 30 };
const cutoff = { key: { id: "cutoff" }, messageTimestamp: (now - day) / 1000 };
const old = { key: { id: "old" }, messageTimestamp: (now - day) / 1000 - 1 };

test("history metadata events can run without importing the full archive", () => {
    assert.equal(shouldProcessHistory(history.FULL), false);
    assert.equal(shouldProcessHistory(undefined), false);
    for (const type of [history.INITIAL_BOOTSTRAP, history.INITIAL_STATUS_V3,
        history.PUSH_NAME, history.RECENT, history.NON_BLOCKING_DATA, history.ON_DEMAND]) {
        assert.equal(typeof type, "number");
        assert.equal(shouldProcessHistory(type), true);
    }
    assert.deepEqual(messagesForLocalHistory([recent, old], history.FULL), []);
    assert.deepEqual(messagesForLocalHistory([recent], history.PUSH_NAME), []);
});

test("initial and recent history admit only messages within the local window", () => {
    for (const type of [history.INITIAL_BOOTSTRAP, history.RECENT]) {
        assert.deepEqual(messagesForLocalHistory([old, cutoff, recent, { key: {} }], type, null, now),
            [cutoff, recent]);
    }
});

test("requested history can return older records, up to one page", () => {
    const batch = Array.from({ length: 120 }, (_, index) => ({
        ...old, key: { id: String(index) },
    }));
    assert.deepEqual(messagesForLocalHistory(batch, history.ON_DEMAND, null, now), []);
    assert.deepEqual(messagesForLocalHistory(batch, history.ON_DEMAND, "request-fixture", now), batch.slice(0, 50));
});
