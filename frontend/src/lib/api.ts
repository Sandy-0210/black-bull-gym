import { createClient, type SupabaseClient } from "@supabase/supabase-js";

const BASE = import.meta.env.VITE_API_URL ?? "http://localhost:8020";

export const supabase: SupabaseClient | null =
  import.meta.env.VITE_SUPABASE_URL && import.meta.env.VITE_SUPABASE_ANON_KEY
    ? createClient(import.meta.env.VITE_SUPABASE_URL, import.meta.env.VITE_SUPABASE_ANON_KEY)
    : null;

const KEY = "bb_token";

async function token(): Promise<string | null> {
  if (supabase) return (await supabase.auth.getSession()).data.session?.access_token ?? null;
  return sessionStorage.getItem(KEY);
}

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const t = await token();
  if (t) headers.set("Authorization", `Bearer ${t}`);
  let response: Response;
  try {
    response = await fetch(BASE + path, { ...init, headers });
  } catch {
    throw new ApiError("Cannot reach the server. Check that the API is running.", 0);
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    const detail = data?.detail;
    const message = Array.isArray(detail)
      ? detail.map((d) => `${d.loc?.at(-1)}: ${d.msg}`).join(", ")
      : (detail ?? `Request failed (${response.status})`);
    if (response.status === 401 && path !== "/auth/login") window.dispatchEvent(new Event("bb:signout"));
    throw new ApiError(message, response.status);
  }
  return response;
}

async function json<T>(path: string, method: string, body?: unknown): Promise<T> {
  const response = await request(path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export const api = {
  get: <T = any>(path: string) => json<T>(path, "GET"),
  post: <T = any>(path: string, body?: unknown) => json<T>(path, "POST", body),
  put: <T = any>(path: string, body?: unknown) => json<T>(path, "PUT", body),
  upload: (path: string, file: File) => {
    const form = new FormData();
    form.set("file", file);
    return request(path, { method: "PUT", body: form });
  },
  blobUrl: async (path: string) => URL.createObjectURL(await (await request(path)).blob()),
  blob: async (path: string) => (await request(path)).blob(),
  async download(path: string, filename: string) {
    const url = await api.blobUrl(path);
    const link = Object.assign(document.createElement("a"), { href: url, download: filename });
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
  async signIn(email: string, password: string) {
    if (supabase) {
      const { error } = await supabase.auth.signInWithPassword({ email, password });
      if (error) throw new ApiError(error.message, 401);
      return;
    }
    const data = await json<{ access_token: string }>("/auth/login", "POST", { email, password });
    sessionStorage.setItem(KEY, data.access_token);
  },
  async signOut() {
    sessionStorage.removeItem(KEY);
    await supabase?.auth.signOut();
  },
  hasSession: async () => Boolean(await token()),
};

export const newKey = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
