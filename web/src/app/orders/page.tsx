"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Ord, apiFetch, getToken } from "@/lib/api";

export default function OrdersPage() {
  const router = useRouter();
  const [orders, setOrders] = useState<Ord[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    apiFetch<{ orders: Ord[] }>("/api/orders")
      .then((res) => setOrders(res.orders || []))
      .catch(() => router.replace("/login"))
      .finally(() => setLoading(false));
  }, [router]);

  if (loading) {
    return <div className="py-10 text-center text-sm text-[var(--muted)]">Loading orders...</div>;
  }

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <h1 className="text-xl font-bold">Your orders</h1>
      {orders.length === 0 ? (
        <div className="card p-8 text-center">
          <p className="text-sm text-[var(--muted)]">No orders yet.</p>
          <Link href="/" className="btn btn-brand mt-4">
            Order with Genie
          </Link>
        </div>
      ) : (
        <div className="space-y-3">
          {orders.map((o) => (
            <Link key={o.order_id} href={`/orders/${o.order_id}`} className="card block p-4 transition hover:border-[var(--brand)]">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <div className="font-semibold">{o.rest_name}</div>
                  <div className="mt-0.5 text-xs text-[var(--muted)]">
                    {o.items.map((x) => `${x.qty}× ${x.name}`).join(", ")}
                  </div>
                </div>
                <div className="text-right">
                  <span
                    className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                      o.status === "CANCELLED"
                        ? "bg-[var(--err-bg)] text-[var(--err)]"
                        : "bg-[var(--safe-bg)] text-[var(--safe)]"
                    }`}
                  >
                    {o.status}
                  </span>
                  <div className="mt-1 text-sm font-bold">₹{o.total}</div>
                </div>
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
