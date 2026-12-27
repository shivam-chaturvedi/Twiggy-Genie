"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ORDER_STEPS, Ord, apiFetch, getToken, streamSse } from "@/lib/api";

export default function OrderDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [ord, setOrd] = useState<Ord | null>(null);
  const [err, setErr] = useState("");
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    const ctrl = new AbortController();
    let timer: ReturnType<typeof setTimeout> | null = null;
    let alive = true;

    async function watch() {
      try {
        await streamSse(
          `/api/orders/${params.id}/events`,
          { method: "GET" },
          (ev, data) => {
            if (ev === "status") {
              setOrd(data as unknown as Ord);
            } else if (ev === "error") {
              setErr(String(data.message || "Order not found"));
              alive = false;
            } else if (ev === "reconnect" && alive) {
              timer = setTimeout(watch, 2000);
            }
          },
          ctrl.signal,
        );
      } catch {
        if (alive && !ctrl.signal.aborted) {
          timer = setTimeout(watch, 3000);
        }
      }
    }

    apiFetch<Ord>(`/api/orders/${params.id}`)
      .then((res) => {
        setOrd(res);
        if (res.status !== "DELIVERED" && res.status !== "CANCELLED") watch();
      })
      .catch((ex) => setErr(ex instanceof Error ? ex.message : "Failed to load order"));

    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
      ctrl.abort();
    };
  }, [params.id, router]);

  async function onCancel() {
    if (!ord?.order_id) return;
    setCancelling(true);
    setErr("");
    try {
      const upd = await apiFetch<Ord>(`/api/orders/${ord.order_id}/cancel`, { method: "POST" });
      setOrd(upd);
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Cancel failed");
    } finally {
      setCancelling(false);
    }
  }

  if (err && !ord) {
    return (
      <div className="mx-auto max-w-2xl card p-6 text-center">
        <p className="text-sm text-[var(--err)]">{err}</p>
        <Link href="/orders" className="btn btn-ghost mt-4">
          Back to orders
        </Link>
      </div>
    );
  }

  if (!ord) {
    return <div className="py-10 text-center text-sm text-[var(--muted)]">Loading order...</div>;
  }

  const curIdx = ORDER_STEPS.indexOf(ord.status || "");

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <Link href="/orders" className="text-xs font-semibold text-[var(--brand)]">
            ← All orders
          </Link>
          <h1 className="mt-1 text-xl font-bold">{ord.rest_name}</h1>
          <p className="text-xs text-[var(--muted)]">Order {ord.order_id}</p>
        </div>
        <span
          className={`rounded-full px-3 py-1 text-xs font-bold ${
            ord.status === "CANCELLED"
              ? "bg-[var(--err-bg)] text-[var(--err)]"
              : "bg-[var(--safe-bg)] text-[var(--safe)]"
          }`}
        >
          {ord.status}
        </span>
      </div>

      {ord.status !== "CANCELLED" && (
        <div className="card p-5">
          <div className="grid grid-cols-5 gap-2">
            {ORDER_STEPS.map((step, i) => {
              const done = i <= curIdx;
              return (
                <div key={step} className="text-center">
                  <div className={`h-2 rounded-full ${done ? "bg-[var(--brand)]" : "bg-stone-200"}`} />
                  <div className={`mt-2 text-[10px] font-semibold ${done ? "text-[var(--ink)]" : "text-[var(--muted)]"}`}>
                    {step.replaceAll("_", " ")}
                  </div>
                </div>
              );
            })}
          </div>
          <p className="mt-3 text-xs text-[var(--muted)]">
            Estimated arrival: {ord.eta_min} min · Delivering to {ord.addr}
          </p>
        </div>
      )}

      <div className="card p-5 space-y-3">
        <h2 className="text-sm font-bold">Items</h2>
        <div className="space-y-2 text-sm">
          {ord.items.map((x) => (
            <div key={x.dish_id} className="flex justify-between">
              <span>
                {x.qty}× {x.name}
              </span>
              <span className="font-medium">₹{x.line_total}</span>
            </div>
          ))}
        </div>
        <div className="border-t border-[var(--line)] pt-3 space-y-1 text-xs text-[var(--muted)]">
          <div className="flex justify-between">
            <span>Subtotal</span>
            <span>₹{ord.subtotal}</span>
          </div>
          <div className="flex justify-between">
            <span>Delivery fee</span>
            <span>₹{ord.delivery_fee}</span>
          </div>
          <div className="flex justify-between">
            <span>Platform fee</span>
            <span>₹{ord.platform_fee}</span>
          </div>
          <div className="flex justify-between">
            <span>GST (5%)</span>
            <span>₹{ord.gst}</span>
          </div>
          <div className="flex justify-between pt-1 text-sm font-bold text-[var(--ink)]">
            <span>Total</span>
            <span>₹{ord.total}</span>
          </div>
        </div>
      </div>

      {err && <div className="rounded-lg bg-[var(--err-bg)] px-3 py-2 text-sm text-[var(--err)]">{err}</div>}

      {ord.can_cancel && (
        <button onClick={onCancel} disabled={cancelling} className="btn btn-ghost w-full text-[var(--err)]">
          {cancelling ? "Cancelling..." : "Cancel order"}
        </button>
      )}
    </div>
  );
}
