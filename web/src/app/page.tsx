"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useRef, useState } from "react";
import {
  Cart,
  ChatMsg,
  Ord,
  Preview,
  Profile,
  ToolTrace,
  UsualOrder,
  apiFetch,
  getToken,
  streamSse,
} from "@/lib/api";

type SpeechRecEvent = { results: { [i: number]: { [j: number]: { transcript: string } } } };
type SpeechRec = {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((e: SpeechRecEvent) => void) | null;
  onend: (() => void) | null;
  onerror: (() => void) | null;
  start: () => void;
  stop: () => void;
};
type SpeechWin = Window & {
  SpeechRecognition?: new () => SpeechRec;
  webkitSpeechRecognition?: new () => SpeechRec;
};

const STARTERS = [
  "Order something spicy under 300 that arrives in 30 minutes",
  "Kuch teekha veg order karo 300 ke andar, bina peanuts",
  "Get me a light veg dinner",
];

export default function ChatPage() {
  const router = useRouter();
  const [prof, setProf] = useState<Profile | null>(null);
  const [msgs, setMsgs] = useState<ChatMsg[]>([]);
  const [cart, setCart] = useState<Cart>({ ok: true, items: [], subtotal: 0 });
  const [preview, setPreview] = useState<Preview | null>(null);
  const [usual, setUsual] = useState<UsualOrder | null>(null);
  const [liveOrd, setLiveOrd] = useState<Ord | null>(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [liveTools, setLiveTools] = useState<ToolTrace[]>([]);
  const [liveText, setLiveText] = useState("");
  const [cartErr, setCartErr] = useState("");
  const [listening, setListening] = useState(false);
  const [speakOn, setSpeakOn] = useState(false);
  const [voiceOk, setVoiceOk] = useState(false);
  const recRef = useRef<SpeechRec | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const w = window as SpeechWin;
    setVoiceOk(Boolean(w.SpeechRecognition || w.webkitSpeechRecognition));
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    Promise.all([
      apiFetch<Profile>("/api/profile"),
      apiFetch<{ messages: ChatMsg[]; usual: UsualOrder | null }>("/api/chat/history"),
      apiFetch<Cart>("/api/cart"),
    ])
      .then(([p, h, c]) => {
        setProf(p);
        setMsgs(h.messages || []);
        setUsual(h.usual || null);
        setCart(c);
      })
      .catch(() => router.replace("/login"));
  }, [router]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [msgs, liveText, liveTools, liveOrd]);

  useEffect(() => {
    if (!liveOrd?.order_id) return;
    if (liveOrd.status === "DELIVERED" || liveOrd.status === "CANCELLED") return;

    const ctrl = new AbortController();
    let timer: ReturnType<typeof setTimeout> | null = null;
    let alive = true;

    async function watch() {
      try {
        await streamSse(
          `/api/orders/${liveOrd?.order_id}/events`,
          { method: "GET" },
          (ev, data) => {
            if (ev === "status") setLiveOrd(data as unknown as Ord);
            else if (ev === "reconnect" && alive) timer = setTimeout(watch, 2000);
          },
          ctrl.signal,
        );
      } catch {
        if (alive && !ctrl.signal.aborted) timer = setTimeout(watch, 3000);
      }
    }

    watch();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
      ctrl.abort();
    };
  }, [liveOrd?.order_id, liveOrd?.status]);

  function speak(txt: string) {
    if (!speakOn || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utt = new SpeechSynthesisUtterance(txt);
    utt.lang = "en-IN";
    window.speechSynthesis.speak(utt);
  }

  function toggleMic() {
    const w = window as SpeechWin;
    const Ctor = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Ctor) return;
    if (listening && recRef.current) {
      recRef.current.stop();
      setListening(false);
      return;
    }
    const rec = new Ctor();
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onresult = (e) => {
      const spoken = e.results[0]?.[0]?.transcript || "";
      if (spoken) setInput((cur) => (cur ? `${cur} ${spoken}` : spoken));
    };
    rec.onend = () => setListening(false);
    rec.onerror = () => setListening(false);
    recRef.current = rec;
    setListening(true);
    rec.start();
  }

  async function sendText(text: string) {
    const clean = text.trim();
    if (!clean || busy) return;
    setInput("");
    setCartErr("");
    setPreview(null);
    setBusy(true);
    setLiveTools([]);
    setLiveText("");

    setMsgs((cur) => [...cur, { id: `u_${Date.now()}`, role: "user", text: clean }]);
    const tools: ToolTrace[] = [];
    let full = "";

    try {
      await streamSse(
        "/api/chat",
        { method: "POST", body: JSON.stringify({ message: clean }) },
        (ev, data) => {
          if (ev === "tool_call") {
            tools.push({ name: String(data.name), args: (data.args as Record<string, unknown>) || {} });
            setLiveTools([...tools]);
          } else if (ev === "tool_result") {
            const idx = tools.findIndex((t) => t.name === data.name && !t.summary);
            if (idx >= 0) {
              tools[idx] = {
                name: String(data.name),
                args: (data.args as Record<string, unknown>) || {},
                summary: String(data.summary || ""),
                ok: Boolean(data.ok),
              };
            } else {
              tools.push({
                name: String(data.name),
                args: (data.args as Record<string, unknown>) || {},
                summary: String(data.summary || ""),
                ok: Boolean(data.ok),
              });
            }
            setLiveTools([...tools]);
          } else if (ev === "cart") {
            setCart(data as unknown as Cart);
          } else if (ev === "order") {
            setLiveOrd(data as unknown as Ord);
          } else if (ev === "text") {
            full += String(data.delta || "");
            setLiveText(full);
          }
        },
      );
      const reply = full || "Done.";
      setMsgs((cur) => [
        ...cur,
        { id: `a_${Date.now()}`, role: "assistant", text: reply, meta: { tools } },
      ]);
      speak(reply);
      const c = await apiFetch<Cart>("/api/cart");
      setCart(c);
    } catch (ex) {
      setMsgs((cur) => [
        ...cur,
        {
          id: `e_${Date.now()}`,
          role: "assistant",
          text: ex instanceof Error ? ex.message : "Something went wrong.",
        },
      ]);
    } finally {
      setLiveText("");
      setLiveTools([]);
      setBusy(false);
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    sendText(input);
  }

  async function resetChat() {
    await apiFetch("/api/chat/history", { method: "DELETE" });
    setMsgs([]);
    setPreview(null);
    setLiveOrd(null);
  }

  async function updateQty(dishId: string, qty: number) {
    setCartErr("");
    setPreview(null);
    try {
      const c = await apiFetch<Cart>("/api/cart/items", {
        method: "POST",
        body: JSON.stringify({ dish_id: dishId, qty }),
      });
      setCart(c);
    } catch (ex) {
      setCartErr(ex instanceof Error ? ex.message : "Update failed");
    }
  }

  async function runPreview() {
    setCartErr("");
    try {
      const p = await apiFetch<Preview>("/api/orders/preview", { method: "POST" });
      setPreview(p);
    } catch (ex) {
      setCartErr(ex instanceof Error ? ex.message : "Preview failed");
    }
  }

  async function confirmManualOrder() {
    if (!preview?.cfm_id) return;
    setCartErr("");
    try {
      const o = await apiFetch<Ord>("/api/orders", {
        method: "POST",
        body: JSON.stringify({
          cfm_id: preview.cfm_id,
          high_ok: preview.needs_high_confirm,
          over_ok: preview.needs_budget_confirm,
        }),
      });
      setLiveOrd(o);
      setPreview(null);
      setCart({ ok: true, items: [], subtotal: 0 });
    } catch (ex) {
      setCartErr(ex instanceof Error ? ex.message : "Order failed");
    }
  }

  if (!prof) {
    return <div className="py-10 text-center text-sm text-[var(--muted)]">Loading Genie...</div>;
  }

  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <section className="card flex h-[calc(100vh-8rem)] flex-col overflow-hidden lg:col-span-2">
        <div className="flex items-center justify-between gap-2 border-b border-[var(--line)] px-4 py-3">
          <div>
            <div className="font-bold">Genie</div>
            <div className="text-xs text-[var(--muted)]">
              {prof.city} · {prof.diet} · budget ₹{prof.budget}
              {prof.allergens.length > 0 ? ` · no ${prof.allergens.join(", ")}` : ""}
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setSpeakOn((v) => !v)}
              className={`btn py-1 text-xs ${speakOn ? "btn-brand" : "btn-ghost"}`}
            >
              {speakOn ? "Voice on" : "Voice off"}
            </button>
            <button onClick={resetChat} className="btn btn-ghost py-1 text-xs">
              New chat
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          {msgs.length === 0 && (
            <div className="space-y-3 py-8 text-center">
              <div className="text-lg font-bold">What are you craving?</div>
              <p className="text-xs text-[var(--muted)]">
                Supports English, Hinglish, and browser voice. Safety rules run in server code over MCP.
              </p>
              <div className="flex flex-wrap justify-center gap-2 pt-2">
                {usual && (
                  <button
                    onClick={() => sendText(`Order my usual from ${usual.rest_name}`)}
                    className="rounded-full border border-orange-200 bg-orange-50 px-3 py-1.5 text-xs font-semibold text-[var(--brand)]"
                  >
                    Your usual: {usual.rest_name} (₹{usual.total})
                  </button>
                )}
                {STARTERS.map((s) => (
                  <button
                    key={s}
                    onClick={() => sendText(s)}
                    className="rounded-full border border-[var(--line)] bg-white px-3 py-1.5 text-xs text-[var(--ink)] hover:border-[var(--brand)]"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}

          {msgs.map((m) => (
            <div key={m.id} className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}>
              <div
                className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm whitespace-pre-wrap ${
                  m.role === "user" ? "bg-[var(--brand)] text-white" : "bg-stone-100 text-[var(--ink)]"
                }`}
              >
                {m.text}
              </div>
              {m.meta?.tools && m.meta.tools.length > 0 && (
                <details className="mt-1.5 max-w-[85%] rounded-xl border border-[var(--line)] bg-white px-3 py-1.5 text-xs">
                  <summary className="cursor-pointer font-semibold text-[var(--muted)]">
                    {m.meta.tools.length} tool call{m.meta.tools.length > 1 ? "s" : ""}
                  </summary>
                  <div className="mt-2 space-y-1.5">
                    {m.meta.tools.map((t, i) => (
                      <div key={i} className="rounded-lg bg-stone-50 p-2 font-mono text-[11px]">
                        <span className={t.ok === false ? "font-bold text-[var(--err)]" : "font-bold text-[var(--safe)]"}>
                          {t.name}
                        </span>{" "}
                        <span className="text-[var(--muted)]">{JSON.stringify(t.args)}</span>
                        {t.summary && <div className="mt-0.5 text-[var(--ink)]">→ {t.summary}</div>}
                      </div>
                    ))}
                  </div>
                </details>
              )}
            </div>
          ))}

          {busy && (
            <div className="flex flex-col items-start gap-2">
              {liveTools.length > 0 && (
                <div className="max-w-[85%] space-y-1 rounded-xl border border-[var(--line)] bg-white p-2.5 text-[11px] font-mono">
                  {liveTools.map((t, i) => (
                    <div key={i}>
                      <span className="font-bold text-[var(--brand)]">{t.name}</span>{" "}
                      <span className="text-[var(--muted)]">{t.summary || "running..."}</span>
                    </div>
                  ))}
                </div>
              )}
              <div className="rounded-2xl bg-stone-100 px-4 py-2.5 text-sm text-[var(--muted)]">
                {liveText || "Thinking..."}
              </div>
            </div>
          )}

          {liveOrd && (
            <div className="rounded-xl border border-emerald-200 bg-[var(--safe-bg)] p-3 text-sm">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <span className="font-bold text-[var(--safe)]">Live order: {liveOrd.status}</span>
                  <div className="text-xs text-stone-700">
                    {liveOrd.rest_name} · ₹{liveOrd.total} · ETA {liveOrd.eta_min}m
                  </div>
                </div>
                <Link href={`/orders/${liveOrd.order_id}`} className="btn btn-ghost py-1 text-xs bg-white">
                  Track
                </Link>
              </div>
            </div>
          )}

          <div ref={endRef} />
        </div>

        <form onSubmit={onSubmit} className="flex gap-2 border-t border-[var(--line)] p-3">
          {voiceOk && (
            <button
              type="button"
              onClick={toggleMic}
              disabled={busy}
              className={`btn shrink-0 px-3 text-xs ${listening ? "btn-brand" : "btn-ghost"}`}
            >
              {listening ? "Stop" : "Mic"}
            </button>
          )}
          <input
            className="inp"
            placeholder="Order or swap..."
            value={input}
            disabled={busy}
            onChange={(e) => setInput(e.target.value)}
          />
          <button className="btn btn-brand shrink-0" disabled={busy || !input.trim()}>
            Send
          </button>
        </form>
      </section>

      <aside className="card h-fit p-4 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="font-bold">Live Cart</h2>
          {cart.eta_min ? <span className="text-xs text-[var(--muted)]">~{cart.eta_min} min</span> : null}
        </div>

        {cart.items.length === 0 ? (
          <p className="py-6 text-center text-sm text-[var(--muted)]">Your cart is empty.</p>
        ) : (
          <div className="space-y-3">
            <div className="text-xs font-semibold uppercase text-[var(--brand)]">{cart.rest_name}</div>
            {cart.items.map((x) => (
              <div key={x.dish_id} className="flex items-center justify-between gap-2 text-sm">
                <div className="min-w-0">
                  <div className="truncate font-medium">{x.name}</div>
                  <div className="text-xs text-[var(--muted)]">₹{x.price} each</div>
                </div>
                <div className="flex items-center gap-1.5">
                  <button onClick={() => updateQty(x.dish_id, x.qty - 1)} className="h-6 w-6 rounded border border-[var(--line)] text-xs">
                    -
                  </button>
                  <span className="w-5 text-center text-xs font-semibold">{x.qty}</span>
                  <button onClick={() => updateQty(x.dish_id, x.qty + 1)} className="h-6 w-6 rounded border border-[var(--line)] text-xs">
                    +
                  </button>
                </div>
              </div>
            ))}

            <div className="border-t border-[var(--line)] pt-2 flex justify-between text-sm font-bold">
              <span>Subtotal</span>
              <span>₹{cart.subtotal}</span>
            </div>

            {!preview && (
              <button onClick={runPreview} className="btn btn-brand w-full">
                Preview order
              </button>
            )}
          </div>
        )}

        {preview && (
          <div className="space-y-2 rounded-xl border border-[var(--line)] bg-stone-50 p-3 text-xs">
            <div className="font-bold">Order preview</div>
            <div className="flex justify-between">
              <span>Subtotal</span>
              <span>₹{preview.subtotal}</span>
            </div>
            <div className="flex justify-between">
              <span>Delivery</span>
              <span>₹{preview.delivery_fee}</span>
            </div>
            <div className="flex justify-between">
              <span>Platform fee</span>
              <span>₹{preview.platform_fee}</span>
            </div>
            <div className="flex justify-between">
              <span>GST (5%)</span>
              <span>₹{preview.gst}</span>
            </div>
            <div className="flex justify-between border-t border-[var(--line)] pt-1 text-sm font-bold">
              <span>Total</span>
              <span>₹{preview.total}</span>
            </div>
            {preview.warnings.map((w, i) => (
              <div key={i} className="rounded-lg bg-[var(--warn-bg)] p-2 text-[var(--warn)]">
                {w}
              </div>
            ))}
            <button onClick={confirmManualOrder} className="btn btn-brand w-full">
              {preview.needs_high_confirm ? "Confirm high-value order" : "Confirm & place order"}
            </button>
          </div>
        )}

        {cartErr && <div className="rounded-lg bg-[var(--err-bg)] px-3 py-2 text-xs text-[var(--err)]">{cartErr}</div>}
      </aside>
    </div>
  );
}
