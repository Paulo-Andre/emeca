from pathlib import Path

from aplicar_correcoes import substitute


def changes(source, overrides, edits):
    instance = source / "src/modules/whatsapp/instance.ts"
    instance_text = edits.get(instance) or instance.read_text()
    if "emeca-history-policy" not in instance_text:
        instance_text = 'import { shouldProcessHistory } from "@/lib/emeca-history-policy";\n' + instance_text
    edits[instance] = substitute(
        instance_text, "            syncFullHistory: true,",
        "            syncFullHistory: false,\n            shouldSyncHistoryMessage: msg => shouldProcessHistory(msg.syncType),",
        "impedir pedido automático de histórico completo",
    )

    store = source / "src/modules/whatsapp/store/index.ts"
    value = edits.get(store) or store.read_text()
    if "emeca-history-policy" not in value:
        value = 'import { messagesForLocalHistory } from "@/lib/emeca-history-policy";\n' + value
    value = substitute(
        value, "({ messages, chats, contacts, isLatest }) => {",
        "({ messages: received, chats, contacts, isLatest, syncType, peerDataRequestSessionId }) => {\n"
        "        const messages = messagesForLocalHistory(received ?? [], syncType, peerDataRequestSessionId);",
        "delimitar persistência de eventos de histórico",
    )
    value = value.replace(", downloadAndSaveMedia }", " }")
    value = substitute(
        value, "fileUrl = triggerWebhook ? await downloadAndSaveMedia(msg, sessionId)\n"
        "            : await storeDeferredMedia(msg, sessionId);",
        "fileUrl = await storeDeferredMedia(msg, sessionId);",
        "armazenar mídias recebidas como descritores",
    )
    edits[store] = value

    actions = source / "src/app/api/sessions/[sessionId]/[action]/route.ts"
    route = edits.get(actions) or actions.read_text()
    start = '            case "logout":\n                // Retrieve instance to logout properly'
    if "authRevoked: true" not in route:
        if route.count(start) != 1:
            raise RuntimeError("O endpoint de logout mudou. Revise o código antes de aplicar.")
        beginning = route.index(start)
        end = route.index("\n                break;", beginning) + len("\n                break;")
        route = route[:beginning] + '''            case "logout": {
                const confirmRevocation = async () => {
                    const session = await prisma.session.findUnique({ where: { sessionId }, select: { status: true } });
                    return session?.status === "LOGGED_OUT" &&
                        await prisma.authState.count({ where: { sessionId } }) === 0;
                };
                const confirmed = () => NextResponse.json({
                    status: true, data: { status: "LOGGED_OUT", authRevoked: true },
                });
                if (await confirmRevocation()) return confirmed();

                const instance = waManager.getInstance(sessionId);
                if (instance?.status !== "CONNECTED" || !instance.socket?.user) {
                    return NextResponse.json({
                        status: false, message: "Retome a conexão antes de desvincular o aparelho.",
                    }, { status: 409 });
                }

                // Baileys emits a loggedOut close event. The instance handler
                // commits that state and credential revocation atomically.
                await instance.socket.logout();
                for (let attempt = 0; attempt < 10; attempt++) {
                    if (await confirmRevocation()) return confirmed();
                    await new Promise(resolve => setTimeout(resolve, 100));
                }
                return NextResponse.json({
                    status: false, message: "A revogação do vínculo ainda não foi confirmada.",
                }, { status: 409 });
            }''' + route[end:]
    edits[actions] = route

    relative = Path("src/lib/emeca-history-policy.ts")
    overlay = (overrides / relative).read_text()
    target = source / relative
    if target.exists() and target.read_text() != overlay:
        raise RuntimeError("A política de sincronização contém alterações locais.")
    edits[target] = overlay
    return edits
