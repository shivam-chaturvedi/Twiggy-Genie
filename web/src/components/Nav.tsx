"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { getToken, setToken } from "@/lib/api";

export default function Nav() {
  const path = usePathname();
  const router = useRouter();
  const [hasTok, setHasTok] = useState(false);
  const [askLogout, setAskLogout] = useState(false);

  useEffect(() => {
    setHasTok(Boolean(getToken()));
  }, [path]);

  useEffect(() => {
    if (!askLogout) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setAskLogout(false);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [askLogout]);

  function confirmLogout() {
    setAskLogout(false);
    setToken("");
    setHasTok(false);
    router.push("/login");
  }

  const links = [
    { href: "/", label: "Genie" },
    { href: "/orders", label: "Orders" },
    { href: "/profile", label: "Profile" },
  ];

  return (
    <>
      <header className="sticky top-0 z-20 border-b border-[var(--line)] bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-2 px-3 sm:px-4">
          <Link href="/" className="flex shrink-0 items-center gap-2 whitespace-nowrap font-bold tracking-tight">
            <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-[var(--brand)] text-xs font-black text-white">
              T
            </span>
            <span className="text-sm sm:text-base">Twiggy Genie</span>
          </Link>

          <nav className="flex items-center gap-0.5 text-xs sm:gap-1 sm:text-sm">
            {hasTok ? (
              <>
                {links.map((lk) => {
                  const active = lk.href === "/" ? path === "/" : path.startsWith(lk.href);
                  return (
                    <Link
                      key={lk.href}
                      href={lk.href}
                      className={`whitespace-nowrap rounded-lg px-2 py-1.5 font-medium transition sm:px-3 ${
                        active ? "bg-orange-50 text-[var(--brand)]" : "text-[var(--muted)] hover:text-[var(--ink)]"
                      }`}
                    >
                      {lk.label}
                    </Link>
                  );
                })}
                <button
                  onClick={() => setAskLogout(true)}
                  className="ml-1 whitespace-nowrap rounded-lg px-2 py-1.5 text-[var(--muted)] hover:bg-stone-100 hover:text-[var(--ink)] sm:ml-2 sm:px-3"
                >
                  Log out
                </button>
              </>
            ) : (
              <>
                <Link href="/login" className="whitespace-nowrap rounded-lg px-2.5 py-1.5 font-medium text-[var(--muted)] hover:text-[var(--ink)] sm:px-3">
                  Log in
                </Link>
                <Link href="/signup" className="btn btn-brand ml-1 whitespace-nowrap py-1.5">
                  Sign up
                </Link>
              </>
            )}
          </nav>
        </div>
      </header>

      {askLogout && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="logout-title"
          onClick={() => setAskLogout(false)}
        >
          <div className="card w-full max-w-sm p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
            <h2 id="logout-title" className="text-base font-bold">
              Log out of Twiggy Genie?
            </h2>
            <p className="mt-1.5 text-sm text-[var(--muted)]">
              You will need to log in again to access your cart, orders, and chat history.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button type="button" onClick={() => setAskLogout(false)} className="btn btn-ghost">
                Cancel
              </button>
              <button type="button" onClick={confirmLogout} className="btn btn-brand">
                Log out
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
