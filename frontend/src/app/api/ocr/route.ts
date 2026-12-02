import { NextResponse } from "next/server";

export async function POST(req: Request) {
  const form = await req.formData();
  const file = form.get("file");
  if (!file) return NextResponse.json({ error: "no file" }, { status: 400 });
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch("http://localhost:8000/ocr", { method: "POST", body: fd });
  const data = await res.json();
  return NextResponse.json(data);
}
