import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { useMe } from "../App";
import { MemberForm, PaymentForm, RenewForm } from "../components/forms";
import { LoginDialog, QrImage, WhatsAppButton } from "../components/extras";
import { Alert, Badge, Modal, Page, Table, useAction, useData } from "../components/ui";
import { SubscriptionActions } from "./Subscriptions";
import { PaymentActions } from "./Payments";
import { api } from "../lib/api";
import { clock, day, money, stamp, words } from "../lib/format";

function Photo({ id, has, name, onChange }: { id: string; has: boolean; name: string; onChange: () => void }) {
  const [url, setUrl] = useState("");
  const [version, setVersion] = useState(0);
  const upload = useAction();
  useEffect(() => {
    if (!has) return;
    let made = "";
    api.blobUrl(`/members/${id}/photo`).then((u) => setUrl((made = u)), () => {});
    return () => { if (made) URL.revokeObjectURL(made); };
  }, [id, has, version]);
  return (
    <label className="cursor-pointer text-center text-xs text-zinc-500" title="Upload photo">
      {url ? <img src={url} alt={name} className="h-20 w-20 rounded-full object-cover" />
        : <span className="flex h-20 w-20 items-center justify-center rounded-full bg-bull/20 text-2xl font-bold text-bull">{name[0]}</span>}
      <span className="mt-1 block">{upload.error || "Change photo"}</span>
      <input type="file" accept="image/jpeg,image/png" className="sr-only" onChange={(e) => {
        const file = e.target.files?.[0];
        if (file) upload.run(async () => { await api.upload(`/members/${id}/photo/upload`, file); setVersion((v) => v + 1); onChange(); });
      }} />
    </label>
  );
}

const Info = ({ label, value }: { label: string; value: React.ReactNode }) => (
  <div><dt className="text-xs uppercase tracking-wide text-zinc-500">{label}</dt><dd className="mt-0.5 text-sm">{value || "—"}</dd></div>
);

export default function MemberProfile() {
  const { id } = useParams();
  const isOwner = useMe().roles.includes("OWNER");
  const { data, error, reload } = useData(`/members/${id}`);
  const templates = useData<any[]>("/whatsapp/templates");
  const [tab, setTab] = useState("Membership");
  const [dialog, setDialog] = useState("");
  const [chosen, setTemplate] = useState("");
  const action = useAction();
  const [done, setDone] = useState("");
  const [qr, setQr] = useState("");
  if (!data) return <Page title="Member" error={error}>{!error && <p className="text-zinc-500">Loading…</p>}</Page>;
  const m = data.member;
  const current = data.current;
  const due = data.subscriptions.find((s: any) => Number(s.balance) > 0);
  const receipt = data.payments.find((p: any) => p.status === "VERIFIED");
  const left: number | null = data.remaining_days;
  const template = chosen || (left == null ? "MEMBERSHIP_ACTIVATED" : left < 0 ? "REMINDER_EXPIRED" : left === 0 ? "REMINDER_EXPIRY_DAY"
    : left === 1 ? "REMINDER_1_DAY" : left === 3 ? "REMINDER_3_DAYS" : "REMINDER_7_DAYS");
  return (
    <Page title={m.full_name} error={error || action.error} actions={
      <>
        <button className="btn" onClick={() => setDialog("renew")}>{data.subscriptions.length ? "Renew membership" : "Activate membership"}</button>
        {due && <button className="btn-ghost" onClick={() => setDialog("pay")}>Record payment</button>}
        {receipt && <button className="btn-ghost" onClick={() => action.run(() => api.download(`/payments/${receipt.id}/receipt.pdf`, `${receipt.receipt_number}.pdf`))}>Latest receipt</button>}
        <button className="btn-ghost" onClick={() => setDialog("edit")}>Edit member</button>
        {m.whatsapp_opt_in && data.subscriptions.some((s: any) => s.expiry_date) && <WhatsAppButton memberId={m.id} template={template} onDone={reload} />}
        <button className="btn-ghost" onClick={() => action.run(async () => { setQr((await api.get(`/attendance/qr/${m.id}`)).code); setDialog("qr"); })}>QR code</button>
        {isOwner && !m.has_login && m.is_active && <button className="btn-ghost" onClick={() => setDialog("login")}>Create portal login</button>}
        {isOwner && !m.is_active && <button className="btn-ghost" onClick={() => {
          if (window.confirm(`Permanently erase ${m.full_name}'s personal data? Payments are kept. This cannot be undone.`)) action.run(async () => { await api.post(`/members/${m.id}/erase`); reload(); });
        }}>Erase personal data</button>}
        <button className="btn-ghost" onClick={() => action.run(async () => { await api.post(`/attendance/check-in/${m.id}`); setDone("Checked in."); reload(); })}>Check in</button>
        {isOwner && <button className="btn-ghost" onClick={() => {
          const verb = m.is_active ? "deactivate" : "reactivate";
          if (window.confirm(`${words(verb)} ${m.full_name}? Their history is kept.`)) action.run(async () => { await api.post(`/members/${m.id}/${verb}`); reload(); });
        }}>{m.is_active ? "Deactivate" : "Reactivate"}</button>}
      </>
    }>
      {done && <Alert tone="info">{done}</Alert>}
      <section className="card flex flex-col gap-5 sm:flex-row">
        <Photo id={m.id} has={m.has_photo} name={m.full_name} onChange={reload} />
        <dl className="grid flex-1 grid-cols-2 gap-4 md:grid-cols-4">
          <Info label="Member ID" value={m.member_code} /><Info label="Status" value={<Badge value={m.status} />} />
          <Info label="Phone" value={m.phone} /><Info label="WhatsApp" value={m.whatsapp_number} />
          <Info label="Email" value={m.email} /><Info label="Registered" value={day(m.registration_date)} />
          <Info label="Emergency contact" value={m.emergency_contact} /><Info label="WhatsApp consent" value={m.whatsapp_opt_in ? "Opted in" : "Not opted in"} />
          <Info label="Current plan" value={current?.plan_name} /><Info label="Start date" value={day(current?.start_date)} />
          <Info label="Expiry date" value={day(m.expiry_date)} /><Info label="Remaining days" value={data.remaining_days} />
          <Info label="Total paid" value={money(data.total_paid)} /><Info label="Outstanding" value={money(data.outstanding)} />
          <Info label="Visits (month / total)" value={`${data.month_visits} / ${data.total_visits}`} /><Info label="Last visit" value={day(data.attendance[0]?.visit_date)} />
          {m.admin_notes && <Info label="Admin notes" value={m.admin_notes} />}
          {isOwner && m.medical_notes && <Info label="Medical notes" value={m.medical_notes} />}
        </dl>
      </section>
      <div className="flex gap-2 overflow-x-auto">
        {["Membership", "Payments", "Attendance", "Communication"].map((t) => (
          <button key={t} onClick={() => setTab(t)} className={tab === t ? "btn" : "btn-ghost"}>{t}</button>
        ))}
      </div>
      {tab === "Membership" && (
        <>
          <Table head={["Plan", "Start", "Expiry", "Amount", "Balance", "Status", ""]} rows={data.subscriptions.map((s: any) => [
            s.plan_name, day(s.start_date), day(s.expiry_date), money(s.final_amount), money(s.balance),
            <Badge value={s.effective_status} />, <SubscriptionActions sub={s} onDone={reload} />,
          ])} />
          <Table head={["When", "Change", "Detail"]} rows={data.history.map((h: any) => [
            stamp(h.created_at), words(h.action),
            <span className="text-zinc-400">{Object.entries(h.detail).filter(([, v]) => v !== null).map(([k, v]) => `${words(k)}: ${v}`).join(" · ")}</span>,
          ])} />
        </>
      )}
      {tab === "Payments" && (
        <Table head={["Date", "Receipt", "Amount", "Method", "Reference", "Status", ""]} rows={data.payments.map((p: any) => [
          day(p.payment_date), p.receipt_number ?? "—", money(p.amount), words(p.method), p.transaction_reference ?? "—",
          <Badge value={p.status} />, <PaymentActions payment={p} onDone={reload} />,
        ])} />
      )}
      {tab === "Attendance" && (
        <Table head={["Date", "Check in", "Check out"]} rows={data.attendance.map((a: any) => [day(a.visit_date), clock(a.check_in_at), clock(a.check_out_at)])} />
      )}
      {tab === "Communication" && (
        <>
          <div className="flex flex-wrap gap-2">
            <select className="input max-w-xs" aria-label="Message template" value={template} onChange={(e) => setTemplate(e.target.value)}>
              {templates.data?.filter((t) => !["PAYMENT_CONFIRMATION", "PROMOTION"].includes(t.key)).map((t) => <option key={t.key} value={t.key}>{words(t.key)}</option>)}
            </select>
            <button className="btn" disabled={!m.whatsapp_opt_in || action.busy}
              onClick={() => action.run(async () => { await api.post("/whatsapp/send", { member_id: m.id, template_key: template }); setDone("Message queued."); reload(); })}>
              Send automatically
            </button>
            {m.whatsapp_opt_in && <WhatsAppButton memberId={m.id} template={template} onDone={reload} label="Open in WhatsApp" />}
          </div>
          <Table head={["Queued", "Message", "Status", "Problem"]} rows={data.messages.map((x: any) => [
            stamp(x.created_at), <span className="whitespace-pre-line text-zinc-300">{x.body}</span>, <Badge value={x.status} />, x.error ?? "",
          ])} />
        </>
      )}
      {dialog === "qr" && <Modal title={`Check-in code · ${m.member_code}`} onClose={() => setDialog("")}><QrImage code={qr} name={m.member_code} /></Modal>}
      {dialog === "login" && <LoginDialog path={`/members/${m.id}/login`} name={m.full_name} onClose={() => setDialog("")} onDone={reload} />}
      {dialog === "edit" && <MemberForm member={m} onClose={() => setDialog("")} onSaved={() => { setDialog(""); reload(); }} />}
      {dialog === "renew" && <RenewForm member={m} onClose={() => setDialog("")} onDone={reload} />}
      {dialog === "pay" && due && <PaymentForm subscription={due} onClose={() => setDialog("")} onDone={reload} />}
    </Page>
  );
}
