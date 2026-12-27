import { QrImage } from "../components/extras";
import { Alert, Badge, Page, Table, useAction, useData } from "../components/ui";
import { api } from "../lib/api";
import { clock, day, money, stamp, words } from "../lib/format";
import { PlanCards } from "./Workouts";

export default function Portal() {
  const { data, error, reload } = useData("/me/overview");
  const action = useAction();
  if (!data) return <Page title="My membership" error={error}>{!error && <p className="text-zinc-500">Loading…</p>}</Page>;
  const m = data.member;
  const days = data.remaining_days;
  const consent = (patch: object) => action.run(async () => {
    await api.put("/me/consent", { whatsapp_opt_in: m.whatsapp_opt_in, marketing_opt_in: m.marketing_opt_in, ...patch });
    reload();
  });
  return (
    <Page title={`Hi, ${m.full_name}`} error={action.error}>
      {days === null ? <Alert tone="info">You do not have an active membership yet.</Alert>
        : days < 0 ? <Alert>Your membership expired on {day(data.expiry_date)}. Ask at reception to renew.</Alert>
        : days <= 7 && <Alert tone="info">Your membership expires {days === 0 ? "today" : `in ${days} day(s)`}.</Alert>}
      <div className="grid gap-4 md:grid-cols-2">
        <section className="card space-y-2 text-sm">
          <div>Member ID <b>{m.member_code}</b></div>
          <div>Valid until <b>{day(data.expiry_date)}</b></div>
          <label className="flex items-center gap-2"><input type="checkbox" checked={m.whatsapp_opt_in} onChange={(e) => consent({ whatsapp_opt_in: e.target.checked })} /> Send me WhatsApp messages about my membership</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={m.marketing_opt_in} disabled={!m.whatsapp_opt_in} onChange={(e) => consent({ marketing_opt_in: e.target.checked })} /> Send me offers too</label>
        </section>
        <section className="card"><h2 className="mb-2 text-center text-sm font-semibold">Show this at reception</h2><QrImage code={data.qr_code} name={m.member_code} /></section>
      </div>
      <h2 className="font-semibold">Memberships</h2>
      <Table head={["Plan", "Start", "Expiry", "Amount", "Balance", "Status"]} rows={data.subscriptions.map((s: any) => [s.plan_name, day(s.start_date), day(s.expiry_date), money(s.final_amount), money(s.balance), <Badge value={s.status} />])} />
      <h2 className="font-semibold">Payments</h2>
      <Table head={["Date", "Amount", "Method", "Status", ""]} rows={data.payments.map((p: any) => [day(p.payment_date), money(p.amount), words(p.method), <Badge value={p.status} />,
        p.status === "VERIFIED" && <button className="btn-ghost" onClick={() => action.run(() => api.download(`/me/payments/${p.id}/receipt.pdf`, `${p.receipt_number}.pdf`))}>Receipt</button>])} />
      <h2 className="font-semibold">Workout plans</h2>
      <PlanCards plans={data.workouts} onDone={(id) => action.run(async () => { await api.post(`/me/exercises/${id}/done`); reload(); })} />
      <h2 className="font-semibold">Training sessions</h2>
      <Table head={["When", "Trainer", "Status"]} rows={data.sessions.map((s: any) => [stamp(s.starts_at), s.trainer_name, <Badge value={s.status} />])} />
      <h2 className="font-semibold">Visits</h2>
      <Table head={["Date", "In", "Out"]} rows={data.attendance.map((a: any) => [day(a.visit_date), clock(a.check_in_at), clock(a.check_out_at)])} />
    </Page>
  );
}
