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

type SpeechAlt = { transcript: string };
type SpeechRes = { isFinal: boolean; [j: number]: SpeechAlt };
type SpeechRecEvent = {
  resultIndex: number;
  results: { length: number; [i: number]: SpeechRes };
};
type SpeechErrEvent = { error?: string };
type SpeechRec = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((e: SpeechRecEvent) => void) | null;
  onend: (() => void) | null;
  onerror: ((e: SpeechErrEvent) => void) | null;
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

const FATAL_MIC_ERRS = new Set(["not-allowed", "service-not-allowed", "audio-capture"]);
const BAR_DELAYS = ["0ms", "140ms", "260ms", "110ms", "220ms"];

function joinParts(...parts: string[]): string {
  return parts
    .map((x) => x.trim())
    .filter(Boolean)
    .join(" ");
}

function appendChunk(prev: string, chunk: string): string {
  const clean = chunk.trim();
  if (!clean) return prev;
  if (!prev) return clean;
  const lowPrev = prev.toLowerCase();
  const lowChunk = clean.toLowerCase();
  if (lowPrev === lowChunk || lowPrev.endsWith(` ${lowChunk}`)) return prev;
  if (lowChunk.startsWith(lowPrev)) return clean;
  return `${prev} ${clean}`;
}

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
  const [cartBusy, setCartBusy] = useState(false);
  const [liveTools, setLiveTools] = useState<ToolTrace[]>([]);
  const [liveText, setLiveText] = useState("");
  const [cartErr, setCartErr] = useState("");
  const [micErr, setMicErr] = useState("");
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [bars, setBars] = useState<number[]>([0, 0, 0, 0, 0]);
  const [meterLive, setMeterLive] = useState(false);
  const [speakOn, setSpeakOn] = useState(false);
  const [voiceOk, setVoiceOk] = useState(false);

  const recRef = useRef<SpeechRec | null>(null);
  const wantListenRef = useRef(false);
  const baseTextRef = useRef("");
  const finalTextRef = useRef("");
  const lastErrRef = useRef("");
  const restartTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const rafRef = useRef<number | null>(null);
  const chatAbortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  function stopMeter() {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
    setMeterLive(false);
    setSpeaking(false);
    setBars([0, 0, 0, 0, 0]);
  }

  async function startMeter() {
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!wantListenRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new Ctx();
      const src = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 64;
      src.connect(analyser);

      streamRef.current = stream;
      audioCtxRef.current = ctx;
      setMeterLive(true);

      const bins = new Uint8Array(analyser.frequencyBinCount);
      const tick = () => {
        if (!wantListenRef.current) return;
        analyser.getByteFrequencyData(bins);
        const picks = [bins[1] || 0, bins[3] || 0, bins[5] || 0, bins[7] || 0, bins[9] || 0];
        const next = picks.map((v) => Math.max(0.18, Math.min(1, v / 180)));
        const avg = picks.reduce((a, b) => a + b, 0) / picks.length;
        setBars(next);
        setSpeaking(avg > 18);
        rafRef.current = requestAnimationFrame(tick);
      };
      rafRef.current = requestAnimationFrame(tick);
    } catch {
      setMeterLive(false);
    }
  }

  function stopMic() {
    wantListenRef.current = false;
    if (restartTimerRef.current) {
      clearTimeout(restartTimerRef.current);
      restartTimerRef.current = null;
    }
    const rec = recRef.current;
    recRef.current = null;
    if (rec) {
      rec.onresult = null;
      rec.onend = null;
      rec.onerror = null;
      try {
        rec.stop();
      } catch {}
    }
    stopMeter();
    setListening(false);
  }

  function launchRec() {
    const w = window as SpeechWin;
    const Ctor = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Ctor || !wantListenRef.current) return;

    const rec = new Ctor();
    rec.lang = "en-IN";
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    lastErrRef.current = "";

    rec.onresult = (e) => {
      let interim = "";
      let finals = finalTextRef.current;
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i];
        const txt = res?.[0]?.transcript || "";
        if (!txt) continue;
        if (res.isFinal) finals = appendChunk(finals, txt);
        else interim = joinParts(interim, txt);
      }
      finalTextRef.current = finals;
      setInput(joinParts(baseTextRef.current, finals, interim));
    };

    rec.onerror = (e) => {
      const code = e?.error || "";
      lastErrRef.current = code;
      if (FATAL_MIC_ERRS.has(code)) {
        setMicErr(
          code === "audio-capture"
            ? "No microphone detected."
            : "Microphone permission blocked. Allow mic access in browser settings.",
        );
        stopMic();
      }
    };

    rec.onend = () => {
      if (!wantListenRef.current) {
        stopMeter();
        setListening(false);
        return;
      }
      if (FATAL_MIC_ERRS.has(lastErrRef.current)) {
        stopMic();
        return;
      }
      baseTextRef.current = joinParts(baseTextRef.current, finalTextRef.current);
      finalTextRef.current = "";
      restartTimerRef.current = setTimeout(() => {
        if (wantListenRef.current) launchRec();
      }, 150);
    };

    recRef.current = rec;
    try {
      rec.start();
    } catch {
      stopMic();
      setMicErr("Could not start microphone.");
    }
  }

  function toggleMic() {
    setMicErr("");
    if (listening) {
      stopMic();
      return;
    }
    const w = window as SpeechWin;
    if (!(w.SpeechRecognition || w.webkitSpeechRecognition)) return;
    baseTextRef.current = input.trim();
    finalTextRef.current = "";
    wantListenRef.current = true;
    setListening(true);
    launchRec();
    startMeter();
  }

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

    return () => {
      stopMic();
      chatAbortRef.current?.abort();
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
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

  function toggleSpeak() {
    setSpeakOn((prev) => {
      if (prev && typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
      return !prev;
    });
  }

  function speak(txt: string) {
    if (!speakOn || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utt = new SpeechSynthesisUtterance(txt);
    utt.lang = "en-IN";
    window.speechSynthesis.speak(utt);
  }

  async function sendText(text: string) {
    const clean = text.trim();
    if (!clean || busy) return;
    stopMic();
    setInput("");
    setMicErr("");
    setCartErr("");
    setPreview(null);
    setBusy(true);
    setLiveTools([]);
    setLiveText("");

    chatAbortRef.current?.abort();
    const ctrl = new AbortController();
    chatAbortRef.current = ctrl;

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
        ctrl.signal,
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
      if (ctrl.signal.aborted) return;
      setMsgs((cur) => [
        ...cur,
        {
          id: `e_${Date.now()}`,
          role: "assistant",
          text: ex instanceof Error ? ex.message : "Something went wrong.",
        },
      ]);
    } finally {
      if (chatAbortRef.current === ctrl) {
        setLiveText("");
        setLiveTools([]);
        setBusy(false);
      }
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    sendText(input);
  }

  async function resetChat() {
    stopMic();
    chatAbortRef.current?.abort();
    await apiFetch("/api/chat/history", { method: "DELETE" });
    setMsgs([]);
    setPreview(null);
    setLiveOrd(null);
    setBusy(false);
  }

  async function updateQty(dishId: string, qty: number) {
    if (cartBusy || qty < 0 || qty > 50) return;
    setCartErr("");
    setPreview(null);
    setCartBusy(true);
    try {
      const c = await apiFetch<Cart>("/api/cart/items", {
        method: "POST",
        body: JSON.stringify({ dish_id: dishId, qty }),
      });
      setCart(c);
    } catch (ex) {
      setCartErr(ex instanceof Error ? ex.message : "Update failed");
    } finally {
      setCartBusy(false);
    }
  }

  async function runPreview() {
    setCartErr("");
    setCartBusy(true);
    try {
      const p = await apiFetch<Preview>("/api/orders/preview", { method: "POST" });
      setPreview(p);
    } catch (ex) {
      setCartErr(ex instanceof Error ? ex.message : "Preview failed");
    } finally {
      setCartBusy(false);
    }
  }

  async function confirmManualOrder() {
    if (!preview?.cfm_id || cartBusy) return;
    setCartErr("");
    setCartBusy(true);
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
    } finally {
      setCartBusy(false);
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
              onClick={toggleSpeak}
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

        {listening && (
          <div className="flex items-center justify-between gap-3 border-t border-orange-200 bg-orange-50 px-4 py-2 text-xs">
            <div className="flex items-center gap-2.5">
              <span className="relative flex h-2.5 w-2.5">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[var(--brand)] opacity-75" />
                <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-[var(--brand)]" />
              </span>
              <div className="flex items-center gap-1" aria-label="Voice level">
                {bars.map((h, i) => (
                  <span
                    key={i}
                    className={`voice-bar ${meterLive ? "" : "voice-bar-idle"}`}
                    style={
                      meterLive
                        ? { transform: `scaleY(${h})` }
                        : { animationDelay: BAR_DELAYS[i] }
                    }
                  />
                ))}
              </div>
              <span className="font-semibold text-[var(--brand-dark)]">
                {meterLive && speaking ? "Speaking..." : "Listening... tap Stop when done"}
              </span>
            </div>
            <button type="button" onClick={stopMic} className="font-semibold text-[var(--brand)] hover:underline">
              Stop
            </button>
          </div>
        )}

        {micErr && (
          <div className="border-t border-red-200 bg-[var(--err-bg)] px-4 py-1.5 text-xs text-[var(--err)]">
            {micErr}
          </div>
        )}

        <form onSubmit={onSubmit} className="flex gap-2 border-t border-[var(--line)] p-3">
          {voiceOk && (
            <button
              type="button"
              onClick={toggleMic}
              disabled={busy}
              aria-pressed={listening}
              className={`btn shrink-0 gap-1.5 px-3 text-xs ${listening ? "btn-brand" : "btn-ghost"}`}
            >
              {listening && <span className="h-2 w-2 animate-pulse rounded-full bg-white" />}
              {listening ? "Stop" : "Mic"}
            </button>
          )}
          <input
            className="inp"
            placeholder="Order or swap..."
            value={input}
            disabled={busy}
            onChange={(e) => {
              const val = e.target.value;
              setInput(val);
              if (listening) {
                baseTextRef.current = val.trim();
                finalTextRef.current = "";
              }
            }}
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
                  <button
                    disabled={cartBusy}
                    onClick={() => updateQty(x.dish_id, x.qty - 1)}
                    className="h-6 w-6 rounded border border-[var(--line)] text-xs disabled:opacity-40"
                  >
                    -
                  </button>
                  <span className="w-5 text-center text-xs font-semibold">{x.qty}</span>
                  <button
                    disabled={cartBusy || x.qty >= 50}
                    onClick={() => updateQty(x.dish_id, x.qty + 1)}
                    className="h-6 w-6 rounded border border-[var(--line)] text-xs disabled:opacity-40"
                  >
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
              <button disabled={cartBusy} onClick={runPreview} className="btn btn-brand w-full">
                {cartBusy ? "Loading..." : "Preview order"}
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
            <button disabled={cartBusy} onClick={confirmManualOrder} className="btn btn-brand w-full">
              {preview.needs_high_confirm ? "Confirm high-value order" : "Confirm & place order"}
            </button>
          </div>
        )}

        {cartErr && <div className="rounded-lg bg-[var(--err-bg)] px-3 py-2 text-xs text-[var(--err)]">{cartErr}</div>}
      </aside>
    </div>
  );
}
