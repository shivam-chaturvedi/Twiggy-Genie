"use client";

import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import { ALLERGENS, API_URL, CITIES, Diet, Profile, apiFetch, getToken } from "@/lib/api";

export default function ProfilePage() {
  const router = useRouter();
  const [prof, setProf] = useState<Profile | null>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    apiFetch<Profile>("/api/profile")
      .then(setProf)
      .catch(() => router.replace("/login"));
  }, [router]);

  function toggleAl(al: string) {
    if (!prof) return;
    const has = prof.allergens.includes(al);
    setProf({
      ...prof,
      allergens: has ? prof.allergens.filter((x) => x !== al) : [...prof.allergens, al],
    });
  }

  async function onSave(e: FormEvent) {
    e.preventDefault();
    if (!prof) return;
    setMsg("");
    setErr("");
    setBusy(true);
    try {
      const upd = await apiFetch<Profile>("/api/profile", {
        method: "PUT",
        body: JSON.stringify({
          name: prof.name,
          addr: prof.addr,
          city: prof.city,
          diet: prof.diet,
          allergens: prof.allergens,
          budget: Number(prof.budget),
        }),
      });
      setProf(upd);
      setMsg("Profile saved.");
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Failed to save");
    } finally {
      setBusy(false);
    }
  }

  function copyTok() {
    const tok = getToken();
    if (!tok || !navigator.clipboard) return;
    navigator.clipboard
      .writeText(tok)
      .then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      })
      .catch(() => setErr("Clipboard blocked. Copy token from browser storage."));
  }

  if (!prof) {
    return <div className="py-10 text-center text-sm text-[var(--muted)]">Loading profile...</div>;
  }

  return (
    <div className="mx-auto grid max-w-3xl gap-6 md:grid-cols-3">
      <form onSubmit={onSave} className="card p-6 md:col-span-2 space-y-4">
        <h1 className="text-lg font-bold">Profile & safety rules</h1>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">Name</label>
            <input className="inp" value={prof.name} onChange={(e) => setProf({ ...prof, name: e.target.value })} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">City</label>
            <select className="inp" value={prof.city} onChange={(e) => setProf({ ...prof, city: e.target.value })}>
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
          <input className="inp" value={prof.addr} onChange={(e) => setProf({ ...prof, addr: e.target.value })} />
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">Diet</label>
            <select className="inp" value={prof.diet} onChange={(e) => setProf({ ...prof, diet: e.target.value as Diet })}>
              <option value="veg">Veg</option>
              <option value="jain">Jain</option>
              <option value="eggetarian">Eggetarian</option>
              <option value="nonveg">Non-veg</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold uppercase text-[var(--muted)]">Budget (₹)</label>
            <input
              className="inp"
              type="number"
              min={50}
              max={50000}
              value={prof.budget}
              onChange={(e) => setProf({ ...prof, budget: Number(e.target.value) })}
            />
          </div>
        </div>

        <div>
          <label className="mb-2 block text-xs font-semibold uppercase text-[var(--muted)]">Allergens</label>
          <div className="flex flex-wrap gap-2">
            {ALLERGENS.map((al) => {
              const on = prof.allergens.includes(al);
              return (
                <button
                  type="button"
                  key={al}
                  onClick={() => toggleAl(al)}
                  className={`rounded-full border px-3 py-1 text-xs font-semibold capitalize ${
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

        {msg && <div className="rounded-lg bg-[var(--safe-bg)] px-3 py-2 text-sm text-[var(--safe)]">{msg}</div>}
        {err && <div className="rounded-lg bg-[var(--err-bg)] px-3 py-2 text-sm text-[var(--err)]">{err}</div>}
        <button className="btn btn-brand" disabled={busy}>
          {busy ? "Saving..." : "Save changes"}
        </button>
      </form>

      <div className="card p-5 space-y-3 h-fit">
        <h2 className="text-sm font-bold">MCP Connection</h2>
        <p className="text-xs text-[var(--muted)]">
          Connect MCP Inspector, Cursor, or Claude Desktop using this endpoint and your bearer token.
        </p>
        <div className="rounded-lg bg-stone-100 p-2.5 font-mono text-xs break-all">{API_URL}/mcp</div>
        <button type="button" onClick={copyTok} className="btn btn-ghost w-full text-xs">
          {copied ? "Copied token" : "Copy bearer token"}
        </button>
      </div>
    </div>
  );
}
