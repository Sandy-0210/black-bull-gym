import { useState } from "react";
import { Alert, Badge, Field, Page, Table, useAction, useData } from "../components/ui";
import { api, supabase } from "../lib/api";
import { words } from "../lib/format";

const blank = { name: "", slug: "", member_prefix: "GY", saas_plan: "STARTER", owner_name: "", owner_email: "", secret: "" };

export default function Platform() {
  const gyms = useData<any[]>("/platform/gyms");
  const [form, setForm] = useState(blank);
  const action = useAction();
  const field = (k: keyof typeof blank, label: string, type = "text") => (
    <Field label={label}><input required type={type} autoComplete="off" className="input" value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} /></Field>
  );
  return (
    <Page title="Super Admin" error={gyms.error}>
      <Table head={["Gym", "Plan", "Members", "Status", ""]} rows={(gyms.data ?? []).map((g) => [
        g.name, words(g.saas_plan), g.members, <Badge value={g.is_active ? "ACTIVE" : "SUSPENDED"} />,
        <button className="btn-ghost" onClick={() => {
          if (window.confirm(`${g.is_active ? "Suspend" : "Restore"} ${g.name}?`)) action.run(async () => { await api.post(`/platform/gyms/${g.id}/toggle`); gyms.reload(); });
        }}>{g.is_active ? "Suspend" : "Restore"}</button>,
      ])} />
      <form className="card grid gap-3 sm:grid-cols-2" onSubmit={(e) => {
        e.preventDefault();
        const { secret, ...rest } = form;
        action.run(async () => {
          await api.post("/platform/gyms", { ...rest, [supabase ? "owner_supabase_user_id" : "owner_password"]: secret });
          setForm(blank); gyms.reload();
        });
      }}>
        <h2 className="font-semibold sm:col-span-2">Create a gym account</h2>
        {field("name", "Gym name")}{field("slug", "Slug (lowercase)")}{field("member_prefix", "Member ID prefix")}
        <Field label="SaaS plan"><select className="input" value={form.saas_plan} onChange={(e) => setForm({ ...form, saas_plan: e.target.value })}><option value="STARTER">Starter</option><option value="PROFESSIONAL">Professional</option><option value="ENTERPRISE">Enterprise</option></select></Field>
        {field("owner_name", "Owner name")}{field("owner_email", "Owner email", "email")}
        {field("secret", supabase ? "Owner Supabase user ID" : "Owner password (10+)", supabase ? "text" : "password")}
        {action.error && <div className="sm:col-span-2"><Alert>{action.error}</Alert></div>}
        <button className="btn sm:col-span-2" disabled={action.busy}>Create gym</button>
      </form>
    </Page>
  );
}
