import CustomMessage from "./CustomMessage";
import { useState } from "react";
import { useMe } from "../App";
import { Alert, Badge, Field, Page, Table, useAction, useData } from "../components/ui";
import { api } from "../lib/api";
import { stamp, words } from "../lib/format";

const when = (d: number) => (d > 0 ? `${d} day(s) before expiry` : d === 0 ? "On the expiry date" : `${-d} day(s) after expiry`);

function History() {
  const { data, error, reload } = useData<any[]>("/whatsapp/messages");
  const action = useAction();
  return (
    <>
      {(error || action.error) && <Alert>{error || action.error}</Alert>}
      <p className="text-sm text-zinc-400">
        Messages marked “To send” are waiting for you: press <b>Send in WhatsApp</b>, then press send in WhatsApp.
        {data && ` ${data.filter((m) => m.status === "TO_SEND").length} waiting.`}
      </p>
      <button className="btn-ghost" onClick={reload}>Refresh</button>
      <Table head={["Queued", "Member", "Number", "Type", "Status", "Problem", ""]} empty="No messages yet."
        rows={(data ?? []).map((m) => [
          stamp(m.created_at), m.member_name, m.to_number, words(m.template_key), <Badge value={m.status} />,
          <span className="text-zinc-400">{m.error}</span>,
          <div className="flex justify-end gap-2">
          {["TO_SEND", "FAILED"].includes(m.status) && <button className="btn" onClick={() => {
            const tab = window.open("", "_blank"); // opened during the click so it is not blocked
            action.run(async () => {
              try {
                const { url } = await api.post(`/whatsapp/messages/${m.id}/open`);
                if (tab) { tab.opener = null; tab.location.href = url; } else window.location.href = url;
                reload();
              } catch (e) {
                tab?.close();
                throw e;
              }
            });
          }}>Send in WhatsApp</button>}
          {["FAILED", "SIMULATED"].includes(m.status) && <button className="btn-ghost" onClick={() => action.run(async () => { await api.post(`/whatsapp/messages/${m.id}/resend`); reload(); })}>Resend</button>}
          </div>,
        ])} />
    </>
  );
}

function Schedule() {
  const schedules = useData<any[]>("/whatsapp/schedules");
  const templates = useData<any[]>("/whatsapp/templates");
  const [draft, setDraft] = useState<any[] | null>(null);
  const action = useAction();
  const rows = draft ?? schedules.data ?? [];
  const change = (i: number, patch: object) => setDraft(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <div className="card space-y-3">
      {rows.map((r, i) => (
        <div key={i} className="grid items-center gap-2 sm:grid-cols-[7rem_1fr_1fr_auto_auto]">
          <input type="number" aria-label="Days before expiry" min={-90} max={90} className="input" value={r.days_before} onChange={(e) => change(i, { days_before: Number(e.target.value) })} />
          <span className="text-sm text-zinc-400">{when(r.days_before)}</span>
          <select className="input" aria-label="Template" value={r.template_id} onChange={(e) => change(i, { template_id: e.target.value })}>
            {templates.data?.map((t) => <option key={t.id} value={t.id}>{words(t.key)}</option>)}
          </select>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={r.is_enabled} onChange={(e) => change(i, { is_enabled: e.target.checked })} /> On</label>
          <button className="btn-ghost" onClick={() => setDraft(rows.filter((_, j) => j !== i))}>Remove</button>
        </div>
      ))}
      <p className="text-xs text-zinc-500">Positive numbers are days before expiry; negative numbers are days after it.</p>
      {action.error && <Alert>{action.error}</Alert>}
      <div className="flex gap-2">
        <button className="btn-ghost" disabled={!templates.data} onClick={() => setDraft([...rows, { days_before: 14, template_id: templates.data![0].id, is_enabled: true }])}>Add reminder</button>
        <button className="btn" disabled={!draft || action.busy} onClick={() => action.run(async () => {
          await api.put("/whatsapp/schedules", rows.map(({ days_before, template_id, is_enabled }) => ({ days_before, template_id, is_enabled })));
          setDraft(null);
          schedules.reload();
        })}>Save schedule</button>
      </div>
    </div>
  );
}

function TemplateCard({ template }: { template: any }) {
  const [form, setForm] = useState({ meta_name: template.meta_name, language: template.language, body: template.body });
  const [saved, setSaved] = useState(false);
  const action = useAction();
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => { setSaved(false); setForm({ ...form, [k]: e.target.value }); };
  return (
    <form className="card space-y-3" onSubmit={(e) => {
      e.preventDefault();
      action.run(async () => { await api.put(`/whatsapp/templates/${template.id}`, { ...form, variables: template.variables }); setSaved(true); });
    }}>
      <h3 className="font-semibold">{words(template.key)}</h3>
      <div className="grid gap-3 sm:grid-cols-[1fr_6rem]">
        <Field label="Approved template name in Meta"><input className="input" value={form.meta_name} onChange={set("meta_name")} /></Field>
        <Field label="Language"><input className="input" value={form.language} onChange={set("language")} /></Field>
      </div>
      <Field label="Body (preview; must match Meta)"><textarea rows={6} className="input" value={form.body} onChange={set("body")} /></Field>
      <p className="text-xs text-zinc-500">{template.variables.map((v: string, i: number) => `{{${i + 1}}} = ${words(v)}`).join(", ")}</p>
      {action.error && <Alert>{action.error}</Alert>}
      <button className="btn-ghost" disabled={action.busy}>{saved ? "Saved" : "Save template"}</button>
    </form>
  );
}

function Connection() {
  const settings = useData("/whatsapp/settings");
  const templates = useData<any[]>("/whatsapp/templates");
  const [form, setForm] = useState<any>(null);
  const [phone, setPhone] = useState("");
  const [key, setKey] = useState("REMINDER_7_DAYS");
  const [note, setNote] = useState("");
  const action = useAction();
  if (!settings.data) return <p className="text-zinc-500">{settings.error || "Loading…"}</p>;
  const s = settings.data;
  const value = form ?? { phone_number_id: s.phone_number_id, waba_id: s.waba_id, api_version: s.api_version, verify_token: s.verify_token, is_enabled: s.is_enabled, access_token: "", app_secret: "" };
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...value, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const field = (k: string, label: string, type = "text", placeholder = "") => (
    <Field label={label}><input type={type} autoComplete="off" className="input" placeholder={placeholder} value={value[k]} onChange={set(k)} /></Field>
  );
  return (
    <>
      {note && <Alert tone="info">{note}</Alert>}
      {action.error && <Alert>{action.error}</Alert>}
      <form className="card grid gap-3 sm:grid-cols-2" onSubmit={(e) => {
        e.preventDefault();
        action.run(async () => {
          await api.put("/whatsapp/settings", { ...value, access_token: value.access_token || null, app_secret: value.app_secret || null });
          setForm(null); setNote("Settings saved."); settings.reload();
        });
      }}>
        {field("phone_number_id", "Phone Number ID")}
        {field("waba_id", "WhatsApp Business Account ID")}
        {field("access_token", "Access token", "password", s.has_access_token ? "Stored — leave blank to keep" : "Not set")}
        {field("app_secret", "Meta app secret", "password", s.has_app_secret ? "Stored — leave blank to keep" : "Not set")}
        {field("api_version", "API version")}
        {field("verify_token", "Webhook verify token")}
        <p className="text-sm text-zinc-400 sm:col-span-2">Webhook URL to enter in Meta: your public API address followed by <code className="break-all text-zinc-200">{s.webhook_path}</code></p>
        <label className="flex items-center gap-2 text-sm sm:col-span-2"><input type="checkbox" checked={value.is_enabled} onChange={set("is_enabled")} /> Sending enabled</label>
        <button className="btn sm:col-span-2" disabled={action.busy}>Save connection</button>
      </form>
      <form className="card flex flex-wrap items-end gap-3" onSubmit={(e) => {
        e.preventDefault();
        action.run(async () => { await api.post("/whatsapp/test", { phone, template_key: key }); setNote("Test queued. The worker sends it within 30 seconds; see History."); });
      }}>
        <Field label="Test number"><input required className="input" value={phone} onChange={(e) => setPhone(e.target.value)} /></Field>
        <Field label="Template"><select className="input" value={key} onChange={(e) => setKey(e.target.value)}>{templates.data?.map((t) => <option key={t.key} value={t.key}>{words(t.key)}</option>)}</select></Field>
        <button className="btn" disabled={action.busy}>Send test message</button>
      </form>
    </>
  );
}

function Templates() {
  const { data, error } = useData<any[]>("/whatsapp/templates");
  return (
    <>
      {error && <Alert>{error}</Alert>}
      <div className="grid gap-4 xl:grid-cols-2">{data?.map((t) => <TemplateCard key={t.id} template={t} />)}</div>
    </>
  );
}

export default function Reminders() {
  const canManage = useMe().roles.some((r) => r === "OWNER" || r === "RECEPTIONIST");
  const [tab, setTab] = useState("History");
  const [note, setNote] = useState("");
  const action = useAction();
  return (
    <Page title="WhatsApp Reminders" error={action.error} actions={canManage &&
      <button className="btn" disabled={action.busy} onClick={() => action.run(async () => {
        const r = await api.post("/whatsapp/run-now");
        setNote(`${r.queued} new reminder(s) queued.`);
      })}>Check today's reminders</button>}>
      {note && <Alert tone="info">{note}</Alert>}
      {canManage && <div className="flex flex-wrap gap-2">{["History", "Schedule", "Templates", "Custom message", "Connection"].map((t) => <button key={t} className={tab === t ? "btn" : "btn-ghost"} onClick={() => setTab(t)}>{t}</button>)}</div>}
      {tab === "History" && <History />}
      {tab === "Schedule" && <Schedule />}
      {tab === "Templates" && <Templates />}
      {tab === "Custom message" && <CustomMessage />}
      {tab === "Connection" && <Connection />}
    </Page>
  );
}
