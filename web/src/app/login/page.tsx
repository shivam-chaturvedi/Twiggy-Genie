"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import { apiFetch, setToken } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setErr("");
    setBusy(true);
    try {
      const res = await apiFetch<{ token: string }>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password: pw }),
      });
      setToken(res.token);
      router.push("/");
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto mt-10 max-w-md card p-6">
      <h1 className="text-xl font-bold">Welcome back</h1>
      <p className="mt-1 text-sm text-[var(--muted)]">Log in to chat with Genie and track orders.</p>

      <form onSubmit={onSubmit} className="mt-5 space-y-4">
        <div>
          <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">Email</label>
          <input className="inp" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">Password</label>
          <input className="inp" type="password" required value={pw} onChange={(e) => setPw(e.target.value)} />
        </div>
        {err && <div className="rounded-lg bg-[var(--err-bg)] px-3 py-2 text-sm text-[var(--err)]">{err}</div>}
        <button className="btn btn-brand w-full" disabled={busy}>
          {busy ? "Logging in..." : "Log in"}
        </button>
      </form>

      <p className="mt-4 text-center text-sm text-[var(--muted)]">
        New here?{" "}
        <Link href="/signup" className="font-semibold text-[var(--brand)]">
          Create account
        </Link>
      </p>
    </div>
  );
}
