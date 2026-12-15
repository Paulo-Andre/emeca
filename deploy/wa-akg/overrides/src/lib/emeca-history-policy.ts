import { proto, type WAMessage } from "@whiskeysockets/baileys";

const History = proto.HistorySync.HistorySyncType;
const DAY = 24 * 60 * 60 * 1000;


export function shouldProcessHistory(syncType?: number | null) {
    // Initial metadata and LID reconciliation still depend on these events in Baileys rc.9.
    return syncType === History.INITIAL_BOOTSTRAP || syncType === History.INITIAL_STATUS_V3 ||
        syncType === History.RECENT || syncType === History.PUSH_NAME || syncType === History.ON_DEMAND ||
        syncType === History.NON_BLOCKING_DATA;
}

export function messagesForLocalHistory(
    messages: readonly WAMessage[], syncType?: number | null, requestId?: string | null, now = Date.now(),
) {
    // Somente a rota que originou o pedido aceita eventos correlacionados, em memória.
    if (syncType === History.ON_DEMAND) return [];
    if (syncType !== History.RECENT && syncType !== History.INITIAL_BOOTSTRAP) return [];
    const seen = new Set<string>();
    return messages.filter(message => {
        const timestamp = Number(message.messageTimestamp) * 1000;
        if (!Number.isFinite(timestamp) || timestamp < now - DAY) return false;
        const id = message.key?.id;
        if (!id || seen.has(id)) return false;
        seen.add(id);
        return true;
    });
}
