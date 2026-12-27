import { useState } from "react";
import { Link } from "react-router-dom";
import { useMe } from "../App";
import { WhatsAppButton } from "../components/extras";
import { PaymentForm, RenewForm } from "../components/forms";
import { Alert, Badge, Field, Modal, Page, Table, useAction, useData } from "../components/ui";
import { api, newKey } from "../lib/api";
import { day, money, words } from "../lib/format";

function ChangePlan({ sub, onClose, onDone }: { sub: any; onClose: () => void; onDone: () => void }) {
  const plans = useData<any[]>("/plans");
  const preview = useData(`/subscriptions/${sub.id}/credit`);
  const [planId, setPlanId] = useState("");
  const [credit, setCredit] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [key] = useState(newKey);
  const [created, setCreated] = useState<any>(null);
  const action = useAction();
  if (created) return <PaymentForm subscription={created} onClose={onClose} onDone={onDone} />;
  return (
    <Modal title={`Change plan from ${sub.plan_name}`} onClose={onClose}>
      <form className="space-y-3" onSubmit={(e) => {
        e.preventDefault();
        action.run(async () => {
          const made = await api.post(`/subscriptions/${sub.id}/change-plan`, { plan_id: planId, credit, reason, idempotency_key: key });
          onDone();
          if (made.status === "PENDING_PAYMENT") setCreated(made); else onClose();
        });
      }}>
        <Field label="New plan"><select required className="input" value={planId} onChange={(e) => setPlanId(e.target.value)}><option value="">Select</option>{plans.data?.filter((p) => p.is_active).map((p) => <option key={p.id} value={p.id}>{p.name} — {money(p.price)}</option>)}</select></Field>
        <Field label="Credit for unused days"><input type="number" min="0" step="0.01" className="input" value={credit ?? preview.data?.credit ?? ""} onChange={(e) => setCredit(e.target.value)} /></Field>
        <Field label="Reason"><input required minLength={3} className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <p className="text-sm text-zinc-400">The current plan stays until the new one is paid. The new plan then starts that day.</p>
        {(action.error || preview.error) && <Alert>{action.error || preview.error}</Alert>}
        <button className="btn w-full" disabled={action.busy || !planId}>Change plan</button>
      </form>
    </Modal>
  );
}

const LABELS: Record<string, string> = { "change-plan": "Change plan", approve: "Activate unpaid", freeze: "Freeze", resume: "Resume", cancel: "Cancel", extend: "Extend", "adjust-dates": "Change dates" };

export function SubscriptionActions({ sub, onDone }: { sub: any; onDone: () => void }) {
  const isOwner = useMe().roles.includes("OWNER");
  const [dialog, setDialog] = useState("");
  const [form, setForm] = useState({ reason: "", days: "7", start_date: "", expiry_date: "" });
  const action = useAction();
  const pending = sub.status === "PENDING_PAYMENT";
  const options = [
    ...(pending && isOwner ? ["approve"] : []),
    ...(sub.status === "ACTIVE" && isOwner ? ["change-plan", "freeze", "extend", "adjust-dates"] : []),
    ...(sub.status === "FROZEN" && isOwner ? ["resume", "adjust-dates"] : []),
    ...(sub.status !== "CANCELLED" && (isOwner || (pending && !Number(sub.paid))) ? ["cancel"] : []),
  ];
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });
  const open = (name: string) => {
    setForm({ reason: "", days: "7", start_date: sub.start_date ?? "", expiry_date: sub.expiry_date ?? "" });
    setDialog(name);
  };
  return (
    <div className="flex justify-end gap-2">
      {Number(sub.balance) > 0 && <button className="btn-ghost" onClick={() => setDialog("pay")}>Pay</button>}
      {!!options.length && (
        <select className="input w-32" aria-label="Subscription actions" value="" onChange={(e) => open(e.target.value)}>
          <option value="">Actions…</option>
          {options.map((o) => <option key={o} value={o}>{LABELS[o]}</option>)}
        </select>
      )}
      {dialog === "pay" && <PaymentForm subscription={sub} onClose={() => setDialog("")} onDone={onDone} />}
      {dialog === "change-plan" && <ChangePlan sub={sub} onClose={() => setDialog("")} onDone={onDone} />}
      {dialog && !["pay", "change-plan"].includes(dialog) && (
        <Modal title={`${LABELS[dialog]} — ${sub.plan_name}`} onClose={() => setDialog("")}>
          <form className="space-y-3" onSubmit={(e) => {
            e.preventDefault();
            const body = dialog === "resume" ? undefined
              : dialog === "extend" ? { reason: form.reason, days: Number(form.days) }
              : dialog === "adjust-dates" ? { reason: form.reason, start_date: form.start_date, expiry_date: form.expiry_date }
              : { reason: form.reason };
            action.run(async () => { await api.post(`/subscriptions/${sub.id}/${dialog}`, body); setDialog(""); onDone(); });
          }}>
            {dialog === "extend" && <Field label="Days to add"><input type="number" min="1" max="365" required className="input" value={form.days} onChange={set("days")} /></Field>}
            {dialog === "adjust-dates" && (
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Start"><input type="date" required className="input" value={form.start_date} onChange={set("start_date")} /></Field>
                <Field label="Expiry"><input type="date" required className="input" value={form.expiry_date} onChange={set("expiry_date")} /></Field>
              </div>
            )}
            {dialog !== "resume" ? <Field label="Reason (saved in the audit log)"><input required minLength={3} className="input" value={form.reason} onChange={set("reason")} /></Field>
              : <p className="text-sm text-zinc-300">The expiry date moves forward by the number of frozen days.</p>}
            {action.error && <Alert>{action.error}</Alert>}
            <button className="btn w-full" disabled={action.busy}>Confirm</button>
          </form>
        </Modal>
      )}
    </div>
  );
}

export default function Subscriptions({ renewals }: { renewals?: boolean }) {
  const statuses = renewals ? ["EXPIRING_SOON", "EXPIRED", "PENDING_PAYMENT"] : ["", "ACTIVE", "EXPIRING_SOON", "EXPIRED", "PENDING_PAYMENT", "FROZEN", "CANCELLED"];
  const [status, setStatus] = useState(statuses[0]);
  const [renew, setRenew] = useState<any>(null);
  const { data, error, reload } = useData<any[]>(`/subscriptions?limit=1000${status ? `&status=${status}` : ""}`);
  // A member who already renewed has a later subscription and needs no follow-up.
  const all = useData<any[]>("/subscriptions?limit=1000");
  const rows = (data ?? []).filter((s) => !renewals || status === "PENDING_PAYMENT" ||
    !(all.data ?? []).some((o) => o.member_id === s.member_id && o.status !== "CANCELLED" && o.id !== s.id && o.created_at > s.created_at));
  const refresh = () => { reload(); all.reload(); };
  return (
    <Page title={renewals ? "Renewals" : "Subscriptions"} error={error}>
      <div className="flex flex-wrap gap-2">
        {statuses.map((s) => <button key={s} className={status === s ? "btn" : "btn-ghost"} onClick={() => setStatus(s)}>{s ? words(s) : "All"}</button>)}
      </div>
      <Table head={["Member", "Plan", "Start", "Expiry", "Amount", "Balance", "Status", ""]} empty={data ? "Nothing to show." : "Loading…"}
        rows={rows.map((s) => [
          <Link to={`/members/${s.member_id}`} className="hover:text-bull">{s.member_name} <span className="text-zinc-500">{s.member_code}</span></Link>,
          s.plan_name, day(s.start_date), day(s.expiry_date), money(s.final_amount), money(s.balance), <Badge value={s.effective_status} />,
          <div className="flex justify-end gap-2">
            {renewals && status !== "PENDING_PAYMENT" && <WhatsAppButton memberId={s.member_id} template={status === "EXPIRED" ? "REMINDER_EXPIRED" : "REMINDER_7_DAYS"} />}
            {renewals && status !== "PENDING_PAYMENT" && <button className="btn" onClick={() => setRenew({ id: s.member_id, full_name: s.member_name })}>Renew</button>}
            <SubscriptionActions sub={s} onDone={refresh} />
          </div>,
        ])} />
      {renew && <RenewForm member={renew} onClose={() => setRenew(null)} onDone={refresh} />}
    </Page>
  );
}
