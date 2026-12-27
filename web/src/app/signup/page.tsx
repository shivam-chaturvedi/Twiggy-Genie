"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import { ALLERGENS, CITIES, Diet, apiFetch, setToken } from "@/lib/api";

export default function SignupPage() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [addr, setAddr] = useState("");
  const [diet, setDiet] = useState<Diet>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [budget, setBudget] = useState(500);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  function toggleAl(al: string) {
    setAllergens((cur) => (cur.includes(al) ? cur.filter((x) => x !== al) : [...cur, al]));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setErr("");
    setBusy(true);
    try {
      const res = await apiFetch<{ token: string }>("/api/auth/signup", {
        method: "POST",
        body: JSON.stringify({
          name: name || "Guest",
          email,
          password: pw,
          city,
          addr: addr || `${city} Center`,
          diet,
          allergens,
          budget: Number(budget) || 500,
        }),
      });
      setToken(res.token);
      router.push("/");
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Signup failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto mt-6 max-w-lg card p-6">
      <h1 className="text-xl font-bold">Create your account</h1>
      <p className="mt-1 text-sm text-[var(--muted)]">
        Your diet and allergen profile is enforced in server code on every tool call.
      </p>

      <form onSubmit={onSubmit} className="mt-5 space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">Name</label>
            <input className="inp" required value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">Email</label>
            <input className="inp" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">Password</label>
            <input className="inp" type="password" minLength={6} required value={pw} onChange={(e) => setPw(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">City</label>
            <select className="inp" value={city} onChange={(e) => setCity(e.target.value)}>
              {CITIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">Delivery address</label>
          <input className="inp" placeholder="Street, area, landmark" value={addr} onChange={(e) => setAddr(e.target.value)} />
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">Diet</label>
            <select className="inp" value={diet} onChange={(e) => setDiet(e.target.value as Diet)}>
              <option value="veg">Veg</option>
              <option value="jain">Jain</option>
              <option value="eggetarian">Eggetarian</option>
              <option value="nonveg">Non-veg</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">Default budget (₹)</label>
            <input className="inp" type="number" min={50} max={50000} value={budget} onChange={(e) => setBudget(Number(e.target.value))} />
          </div>
        </div>

        <div>
          <label className="mb-2 block text-xs font-semibold uppercase text-[var(--muted)]">Allergens</label>
          <div className="flex flex-wrap gap-2">
            {ALLERGENS.map((al) => {
              const on = allergens.includes(al);
              return (
                <button
                  type="button"
                  key={al}
                  onClick={() => toggleAl(al)}
                  className={`rounded-full border px-3 py-1 text-xs font-semibold capitalize transition ${
                    on
                      ? "border-[var(--err)] bg-[var(--err-bg)] text-[var(--err)]"
                      : "border-[var(--line)] bg-white text-[var(--muted)]"
                  }`}
                >
                  {al.replace("_", " ")}
                </button>
              );
            })}
          </div>
        </div>

        {err && <div className="rounded-lg bg-[var(--err-bg)] px-3 py-2 text-sm text-[var(--err)]">{err}</div>}
        <button className="btn btn-brand w-full" disabled={busy}>
          {busy ? "Creating..." : "Create account"}
        </button>
      </form>

      <p className="mt-4 text-center text-sm text-[var(--muted)]">
        Already have an account?{" "}
        <Link href="/login" className="font-semibold text-[var(--brand)]">
          Log in
        </Link>
      </p>
    </div>
  );
}
