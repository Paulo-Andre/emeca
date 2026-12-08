import { NextResponse } from "next/server";

export function POST() {
    return NextResponse.json({ status: false, message: "Use a fila de limpeza do EMECA." }, { status: 410 });
}
