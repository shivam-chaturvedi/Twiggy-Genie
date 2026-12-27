export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";

export type Profile = {
  id: string;
  email: string;
  name: string;
  addr: string;
  city: string;
  lat: number;
  lng: number;
  diet: Diet;
  allergens: string[];
  budget: number;
};

export type CartLine = {
  dish_id: string;
  name: string;
  price: number;
  qty: number;
  line_total: number;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[] | null;
};

export type Cart = {
  ok: boolean;
  rest_id?: string | null;
  rest_name?: string | null;
  items: CartLine[];
  subtotal: number;
  eta_min?: number | null;
};

export type Preview = {
  ok: boolean;
  cfm_id?: string | null;
  rest_id?: string | null;
  rest_name?: string | null;
  items: CartLine[];
  subtotal: number;
  delivery_fee: number;
  platform_fee: number;
  gst: number;
  total: number;
  eta_min: number;
  warnings: string[];
  needs_high_confirm: boolean;
  needs_budget_confirm: boolean;
  error?: { code: string; message: string } | null;
};

export type Ord = {
  ok: boolean;
  order_id?: string | null;
  status?: string | null;
  rest_id?: string | null;
  rest_name?: string | null;
  items: CartLine[];
  subtotal: number;
  delivery_fee: number;
  platform_fee: number;
  gst: number;
  total: number;
  eta_min: number;
  addr?: string | null;
  placed_at?: string | null;
  cancelled_at?: string | null;
  can_cancel: boolean;
  error?: { code: string; message: string } | null;
};

export type ToolTrace = {
  name: string;
  args: Record<string, unknown>;
  summary?: string;
  ok?: boolean;
};

export type ChatMsg = {
  id: string;
  role: "user" | "assistant";
  text: string;
  meta?: { tools?: ToolTrace[]; order_id?: string };
  created_at?: string;
};

export type UsualOrder = {
  order_id: string;
  rest_id: string;
  rest_name: string;
  summary: string;
  total: number;
};

export const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
export const ALLERGENS = ["peanut", "dairy", "gluten", "shellfish", "soy", "egg", "tree_nut"];
export const ORDER_STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

export function getToken(): string {
  if (typeof window === "undefined") return "";
  return localStorage.getItem("tg_tok") || "";
}

export function setToken(tok: string) {
  if (typeof window === "undefined") return;
  if (tok) localStorage.setItem("tg_tok", tok);
  else localStorage.removeItem("tg_tok");
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const tok = getToken();
  const hdrs: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init.headers as Record<string, string>),
  };
  if (tok) hdrs.Authorization = `Bearer ${tok}`;
  const res = await fetch(`${API_URL}${path}`, { ...init, headers: hdrs });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg =
      typeof data?.detail === "string"
        ? data.detail
        : data?.detail?.message || data?.message || `HTTP ${res.status}`;
    throw new Error(msg);
  }
  return data as T;
}

export async function streamSse(
  path: string,
  init: RequestInit,
  onEvent: (event: string, data: Record<string, unknown>) => void,
  signal?: AbortSignal,
) {
  const tok = getToken();
  const hdrs: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
    ...(init.headers as Record<string, string>),
  };
  if (tok) hdrs.Authorization = `Bearer ${tok}`;

  const res = await fetch(`${API_URL}${path}`, { ...init, headers: hdrs, signal });
  if (!res.ok || !res.body) {
    throw new Error(`Stream failed (${res.status})`);
  }

  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop() || "";

    for (const part of parts) {
      let ev = "message";
      let dataRaw = "";
      for (const line of part.split("\n")) {
        if (line.startsWith("event:")) ev = line.slice(6).trim();
        else if (line.startsWith("data:")) dataRaw += line.slice(5).trim();
      }
      if (!dataRaw) continue;
      try {
        onEvent(ev, JSON.parse(dataRaw));
      } catch {
        onEvent(ev, { raw: dataRaw });
      }
    }
  }
}
