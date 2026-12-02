"use client";

import { useState } from "react";

type Passage = { ref: string; text: string };
type AskResponse = {
  mode: string;
  answer: string | null;
  refused: boolean;
  passages: Passage[];
  corpus_as_of: string | null;
  stale_law_warning: string | null;
  disclaimer: string;
};

export default function Home() {
  const [q, setQ] = useState("");
  const [data, setData] = useState<AskResponse | null>(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  async function ask() {
    setLoading(true);
    setErr("");
    setData(null);
    try {
      const res = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: q }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setData(await res.json());
    } catch (e) {
      setErr(String(e));
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <header className="bg-slate-900 text-white px-6 py-4 flex justify-between items-center">
        <h1 className="text-xl font-bold">GST Copilot</h1>
        <span className="text-xs text-emerald-300">Statutory RAG</span>
      </header>
      <section className="max-w-3xl mx-auto px-6 py-10">
        <div className="flex gap-2">
          <input
            className="flex-1 border rounded-lg px-4 py-2"
            placeholder="Ask a GST question..."
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <button
            className="bg-emerald-600 text-white px-5 py-2 rounded-lg disabled:opacity-50"
            onClick={ask}
            disabled={loading || q.trim().length < 3}
          >
            {loading ? "..." : "Ask"}
          </button>
        </div>
        {err && <p className="mt-4 text-red-600 text-sm">{err}</p>}
        {data && (
          <div className="mt-6 space-y-4">
            {data.corpus_as_of && (
              <p className="text-xs text-slate-500">Corpus as of {data.corpus_as_of}</p>
            )}
            {data.stale_law_warning && (
              <p className="text-xs bg-amber-100 text-amber-800 p-3 rounded">
                {data.stale_law_warning}
              </p>
            )}
            {data.refused || !data.answer ? (
              <p className="bg-slate-200 p-4 rounded">Abstained: no confident answer.</p>
            ) : (
              <p className="bg-white border p-4 rounded leading-relaxed">{data.answer}</p>
            )}
            {data.passages.length > 0 && (
              <div>
                <h2 className="text-sm font-semibold mb-2">Cited passages</h2>
                <ul className="space-y-2">
                  {data.passages.map((p) => (
                    <li key={p.ref} className="text-xs bg-white border p-3 rounded">
                      <span className="font-mono text-emerald-700">{p.ref}</span>
                      <p className="mt-1 text-slate-600 line-clamp-3">{p.text}</p>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <p className="text-xs text-slate-400">{data.disclaimer}</p>
          </div>
        )}
      </section>
    </main>
  );
}
