import { motion } from "framer-motion";
import { X } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { words } from "../lib/format";
import { api } from "../lib/api";

export function useData<T = any>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    api.get<T>(path).then(
      (d) => live && (setData(d), setError("")),
      (e) => live && setError(e.message),
    );
    return () => { live = false; };
  }, [path, tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, error, reload };
}

export function Page({ title, actions, error, children }: { title: string; actions?: ReactNode; error?: string; children: ReactNode }) {
  return (
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="space-y-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
        <div className="flex flex-wrap gap-2">{actions}</div>
      </header>
      {error && <Alert>{error}</Alert>}
      {children}
    </motion.div>
  );
}

export const Alert = ({ children, tone = "error" }: { children: ReactNode; tone?: "error" | "info" }) => (
  <div role="alert" className={`rounded-lg border px-4 py-3 text-sm ${tone === "error" ? "border-red-900 bg-red-950/50 text-red-200" : "border-amber-900 bg-amber-950/40 text-amber-200"}`}>
    {children}
  </div>
);

const TONES: Record<string, string> = {
  ACTIVE: "bg-emerald-500/15 text-emerald-300", VERIFIED: "bg-emerald-500/15 text-emerald-300",
  DELIVERED: "bg-emerald-500/15 text-emerald-300", READ: "bg-emerald-500/15 text-emerald-300",
  SENT: "bg-sky-500/15 text-sky-300", QUEUED: "bg-sky-500/15 text-sky-300",
  EXPIRING_SOON: "bg-amber-500/15 text-amber-300", PENDING: "bg-amber-500/15 text-amber-300",
  PENDING_PAYMENT: "bg-amber-500/15 text-amber-300", SIMULATED: "bg-violet-500/15 text-violet-300",
  EXPIRED: "bg-red-500/15 text-red-300", FAILED: "bg-red-500/15 text-red-300", REJECTED: "bg-red-500/15 text-red-300",
};

export const Badge = ({ value }: { value: string }) => (
  <span className={`whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${TONES[value] ?? "bg-zinc-500/15 text-zinc-300"}`}>
    {value === "NONE" ? "No plan" : value === "DEACTIVATED" ? "Removed" : value === "MANUAL" ? "Opened in WhatsApp" : value === "TO_SEND" ? "To send" : words(value)}
  </span>
);

export function Table({ head, rows, empty = "Nothing here yet." }: { head: string[]; rows: ReactNode[][]; empty?: string }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-line bg-panel">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-line text-xs uppercase tracking-wide text-zinc-400">
          <tr>{head.map((h, i) => <th key={i} className="px-4 py-3 font-medium">{h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-b border-line/60 last:border-0 hover:bg-white/[.02]">
              {row.map((cell, j) => <td key={j} className="px-4 py-3 align-middle">{cell}</td>)}
            </tr>
          ))}
          {!rows.length && <tr><td colSpan={head.length} className="px-4 py-8 text-center text-zinc-500">{empty}</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 p-4 sm:pt-16">
      <motion.div initial={{ scale: 0.97, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} role="dialog" aria-label={title}
        className="w-full max-w-xl rounded-xl border border-line bg-panel p-6">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button onClick={onClose} aria-label="Close" className="cursor-pointer text-zinc-400 hover:text-white"><X size={18} /></button>
        </div>
        {children}
      </motion.div>
    </div>
  );
}

export const Field = ({ label, error, children, wide }: { label: string; error?: string; children: ReactNode; wide?: boolean }) => (
  <label className={`block ${wide ? "sm:col-span-2" : ""}`}>
    <span className="label">{label}</span>
    {children}
    {error && <span className="mt-1 block text-xs text-red-400">{error}</span>}
  </label>
);

/** Run an action, showing its error and blocking double clicks. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await fn();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}
