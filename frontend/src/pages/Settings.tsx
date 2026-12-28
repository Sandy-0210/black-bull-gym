import { useState } from "react";
import { useMe } from "../App";
import { Alert, Badge, Field, Page, Table, useAction, useData } from "../components/ui";
import { api, supabase } from "../lib/api";
import { words } from "../lib/format";

function Gym() {
  const { data, error, reload } = useData("/settings");
  const [form, setForm] = useState<any>(null);
  const [saved, setSaved] = useState(false);
  const action = useAction();
  const value = form ?? data;
  if (!value) return <p className="text-zinc-500">{error || "Loading…"}</p>;
  const field = (k: string, label: string, type = "text") => (
    <Field label={label}><input type={type} className="input" value={value[k]} onChange={(e) => { setSaved(false); setForm({ ...value, [k]: type === "number" ? Number(e.target.value) : e.target.value }); }} /></Field>
  );
  return (
    <form className="card grid gap-3 sm:grid-cols-2" onSubmit={(e) => {
      e.preventDefault();
      action.run(async () => { await api.put("/settings", value); setSaved(true); reload(); });
    }}>
      <h2 className="font-semibold sm:col-span-2">Gym details</h2>
      {field("name", "Gym name")}{field("timezone", "Timezone")}{field("address", "Address (on receipts)")}{field("contact_phone", "Contact phone")}
      {field("instagram_url", "Instagram link (added to bill messages)")}
      {field("expiring_soon_days", "“Expiring soon” window (days)", "number")}{field("reminder_hour", "Send reminders from (hour, 0–23)", "number")}
      {action.error && <div className="sm:col-span-2"><Alert>{action.error}</Alert></div>}
      <button className="btn sm:col-span-2" disabled={action.busy}>{saved ? "Saved" : "Save"}</button>
    </form>
  );
}

function Staff() {
  const staff = useData<any[]>("/staff");
  const blank = { full_name: "", email: "", role: "RECEPTIONIST", secret: "" };
  const [form, setForm] = useState(blank);
  const action = useAction();
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value });
  return (
    <section className="space-y-3">
      <h2 className="font-semibold">Staff accounts</h2>
      <Table head={["Name", "Email", "Role", "Status", ""]} rows={(staff.data ?? []).map((u) => [
        u.full_name, u.email, words(u.role), <Badge value={u.is_active ? "ACTIVE" : "DISABLED"} />,
        <div className="flex justify-end gap-2">
          <button className="btn-ghost" onClick={() => action.run(async () => { await api.post(`/staff/${u.id}/toggle`); staff.reload(); })}>{u.is_active ? "Disable" : "Enable"}</button>
          {!u.is_active && <button className="btn-ghost text-bull" onClick={() => {
            if (window.confirm(`Remove ${u.full_name} (${u.email})? This login is deleted and cannot be restored.`))
              action.run(async () => { await api.post(`/staff/${u.id}/remove`); staff.reload(); });
          }}>Remove</button>}
        </div>,
      ])} />
      <form className="card grid gap-3 sm:grid-cols-2" onSubmit={(e) => {
        e.preventDefault();
        const { secret, ...rest } = form;
        action.run(async () => {
          await api.post("/staff", { ...rest, [supabase ? "supabase_user_id" : "password"]: secret });
          setForm(blank); staff.reload();
        });
      }}>
        <Field label="Name"><input required className="input" value={form.full_name} onChange={set("full_name")} /></Field>
        <Field label="Email"><input required type="email" className="input" value={form.email} onChange={set("email")} /></Field>
        <Field label="Role"><select className="input" value={form.role} onChange={set("role")}><option value="RECEPTIONIST">Receptionist</option><option value="OWNER">Owner / Admin</option></select></Field>
        <Field label={supabase ? "Supabase user ID" : "Temporary password (10+)"}><input required type={supabase ? "text" : "password"} autoComplete="new-password" minLength={10} className="input" value={form.secret} onChange={set("secret")} /></Field>
        {action.error && <div className="sm:col-span-2"><Alert>{action.error}</Alert></div>}
        <button className="btn sm:col-span-2" disabled={action.busy}>Add staff member</button>
      </form>
    </section>
  );
}

function Password() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [done, setDone] = useState(false);
  const action = useAction();
  return (
    <form className="card grid gap-3 sm:grid-cols-2" onSubmit={(e) => {
      e.preventDefault();
      action.run(async () => {
        if (supabase) {
          const { error } = await supabase.auth.updateUser({ password: next });
          if (error) throw error;
          setDone(true);
          return;
        }
        await api.post("/auth/change-password", { current_password: current, new_password: next });
        window.dispatchEvent(new Event("bb:signout"));
      });
    }}>
      <h2 className="font-semibold sm:col-span-2">Change password</h2>
      {!supabase && <Field label="Current password"><input type="password" required className="input" value={current} onChange={(e) => setCurrent(e.target.value)} /></Field>}
      <Field label="New password (10+)"><input type="password" required minLength={10} className="input" value={next} onChange={(e) => setNext(e.target.value)} /></Field>
      {done && <div className="sm:col-span-2"><Alert tone="info">Password changed.</Alert></div>}
      {action.error && <div className="sm:col-span-2"><Alert>{action.error}</Alert></div>}
      <button className="btn sm:col-span-2" disabled={action.busy}>Change password</button>
    </form>
  );
}

export default function Settings() {
  const { roles } = useMe();
  const canManage = roles.some((r) => r === "OWNER" || r === "RECEPTIONIST");
  return (
    <Page title="Settings">
      {canManage && <Gym />}
      {roles.includes("OWNER") && <Staff />}
      <Password />
    </Page>
  );
}
