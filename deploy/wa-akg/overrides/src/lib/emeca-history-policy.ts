import { proto, type WAMessage } from "@whiskeysockets/baileys";

const History = proto.HistorySync.HistorySyncType;
const DAY = 24 * 60 * 60 * 1000;
const PAGE = 50;

export function shouldProcessHistory(syncType?: number | null) {
    // Initial metadata and LID reconciliation still depend on these events in Baileys rc.9.
    return syncType === History.INITIAL_BOOTSTRAP || syncType === History.INITIAL_STATUS_V3 ||
        syncType === History.RECENT || syncType === History.PUSH_NAME || syncType === History.ON_DEMAND ||
        syncType === History.NON_BLOCKING_DATA;
}

export function messagesForLocalHistory(
    messages: readonly WAMessage[], syncType?: number | null, requestId?: string | null, now = Date.now(),
) {
    if (syncType === History.ON_DEMAND) return requestId ? messages.slice(0, PAGE) : [];
    if (syncType !== History.RECENT && syncType !== History.INITIAL_BOOTSTRAP) return [];
    return messages.filter(message => {
        const timestamp = Number(message.messageTimestamp) * 1000;
        return Number.isFinite(timestamp) && timestamp >= now - DAY;
    });
}
