import { Download, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMe } from "../App";
import { MemberForm } from "../components/forms";
import { Badge, Page, Table, useAction, useData } from "../components/ui";
import { api } from "../lib/api";
import { day, words } from "../lib/format";

const STATUSES = ["ACTIVE", "EXPIRING_SOON", "EXPIRED", "PENDING_PAYMENT", "FROZEN", "CANCELLED", "NONE", "DEACTIVATED"];
const SIZE = 50;

export default function Members() {
  const isOwner = useMe().roles.includes("OWNER");
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [plan, setPlan] = useState("");
  const [page, setPage] = useState(0);
  const [adding, setAdding] = useState(false);
  const exporting = useAction();
  useEffect(() => { const t = setTimeout(() => { setQ(text); setPage(0); }, 300); return () => clearTimeout(t); }, [text]);
  const params = new URLSearchParams({ q, status, limit: String(SIZE), offset: String(page * SIZE), ...(plan && { plan_id: plan }) });
  const { data, error, reload } = useData(`/members?${params}`);
  const changing = useAction();
  const plans = useData<any[]>("/plans");
  return (
    <Page title="Members" error={error || exporting.error || changing.error} actions={
      <>
        {isOwner && <button className="btn-ghost" onClick={() => exporting.run(() => api.download("/members/export.csv", "members.csv"))}><Download size={15} /> Export</button>}
        <button className="btn" onClick={() => setAdding(true)}><Plus size={16} /> Add member</button>
      </>
    }>
      <div className="grid gap-3 sm:grid-cols-3">
        <input className="input" placeholder="Search name, phone or ID" value={text} onChange={(e) => setText(e.target.value)} />
        <select className="input" aria-label="Status filter" value={status} onChange={(e) => { setStatus(e.target.value); setPage(0); }}>
          <option value="">All statuses</option>
          {STATUSES.map((s) => <option key={s} value={s}>{s === "NONE" ? "No plan" : s === "DEACTIVATED" ? "Removed" : words(s)}</option>)}
        </select>
        <select className="input" aria-label="Plan filter" value={plan} onChange={(e) => { setPlan(e.target.value); setPage(0); }}>
          <option value="">All plans</option>
          {plans.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </div>
      <Table head={["ID", "Name", "Phone", "Plan", "Expires", "Status", ...(isOwner ? [""] : [])]} empty={data ? "No members match." : "Loading…"}
        rows={(data?.items ?? []).map((m: any) => [
          <span className="text-zinc-400">{m.member_code}</span>,
          <Link className="font-medium hover:text-bull" to={`/members/${m.id}`}>{m.full_name}</Link>,
          m.phone, m.plan_name ?? "—", day(m.expiry_date), <Badge value={m.status} />,
          ...(isOwner ? [<button className="btn-ghost" onClick={() => {
            const ask = m.is_active
              ? `Remove ${m.full_name}? They will leave your member lists and reminders. Payment history is kept, and you can restore them later.`
              : `Restore ${m.full_name}?`;
            if (window.confirm(ask)) changing.run(async () => { await api.post(`/members/${m.id}/${m.is_active ? "deactivate" : "reactivate"}`); reload(); });
          }}>{m.is_active ? "Remove" : "Restore"}</button>] : []),
        ])} />
      {data && data.total > SIZE && (
        <div className="flex items-center justify-end gap-3 text-sm text-zinc-400">
          <button className="btn-ghost" disabled={!page} onClick={() => setPage(page - 1)}>Previous</button>
          Page {page + 1} of {Math.ceil(data.total / SIZE)}
          <button className="btn-ghost" disabled={(page + 1) * SIZE >= data.total} onClick={() => setPage(page + 1)}>Next</button>
        </div>
      )}
      {adding && <MemberForm onClose={() => setAdding(false)} onSaved={(m) => navigate(`/members/${m.id}`)} />}
    </Page>
  );
}
