import { zodResolver } from "@hookform/resolvers/zod";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { useMe } from "../App";
import { Alert, Field, Modal, Page, useAction, useData } from "../components/ui";
import { api } from "../lib/api";
import { money } from "../lib/format";

const amount = z.coerce.number().min(0, "Cannot be negative");
const schema = z.object({
  name: z.string().trim().min(1, "Required"), description: z.string(), access_privileges: z.string(),
  duration_value: z.coerce.number().int().positive("Must be at least 1"), duration_unit: z.enum(["MONTH", "DAY"]),
  price: amount, joining_fee: amount, discount: amount, tax_percent: amount.max(100), is_active: z.boolean(),
});

function PlanForm({ plan, onClose, onSaved }: { plan: any; onClose: () => void; onSaved: () => void }) {
  const action = useAction();
  const { register, handleSubmit, formState: { errors } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: {
      name: plan.name ?? "", description: plan.description ?? "", access_privileges: plan.access_privileges ?? "",
      duration_value: plan.duration_value ?? 1, duration_unit: plan.duration_unit ?? "MONTH", price: Number(plan.price ?? 0),
      joining_fee: Number(plan.joining_fee ?? 0), discount: Number(plan.discount ?? 0), tax_percent: Number(plan.tax_percent ?? 0),
      is_active: plan.is_active ?? true,
    },
  });
  const field = (name: keyof z.infer<typeof schema>, label: string, type = "number", wide = false) => (
    <Field label={label} error={errors[name]?.message as string | undefined} wide={wide}><input type={type} step="any" className="input" {...register(name)} /></Field>
  );
  return (
    <Modal title={plan.id ? "Edit plan" : "New plan"} onClose={onClose}>
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={handleSubmit((v) => action.run(async () => {
        await (plan.id ? api.put(`/plans/${plan.id}`, v) : api.post("/plans", v));
        onSaved();
      }))}>
        {field("name", "Plan name", "text", true)}
        {field("duration_value", "Duration")}
        <Field label="Unit"><select className="input" {...register("duration_unit")}><option value="MONTH">Months</option><option value="DAY">Days</option></select></Field>
        {field("price", "Price (₹)")}{field("joining_fee", "Joining fee (₹)")}{field("discount", "Discount (₹)")}{field("tax_percent", "Tax %")}
        {field("description", "Description", "text", true)}
        {field("access_privileges", "Access privileges", "text", true)}
        <label className="flex items-center gap-2 text-sm sm:col-span-2"><input type="checkbox" {...register("is_active")} /> Available for new subscriptions</label>
        <div className="space-y-3 sm:col-span-2">
          {action.error && <Alert>{action.error}</Alert>}
          <button className="btn w-full" disabled={action.busy}>Save plan</button>
        </div>
      </form>
    </Modal>
  );
}

export default function Plans() {
  const canManage = useMe().roles.some((r) => r === "OWNER" || r === "RECEPTIONIST");
  const { data, error, reload } = useData<any[]>("/plans");
  const [editing, setEditing] = useState<any>(null);
  const removing = useAction();
  return (
    <Page title="Membership Plans" error={error || removing.error} actions={canManage && <button className="btn" onClick={() => setEditing({})}><Plus size={16} /> New plan</button>}>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {data?.map((p) => (
          <div key={p.id} className={`card flex flex-col gap-2 ${p.is_active ? "" : "opacity-50"}`}>
            <div className="text-sm font-semibold uppercase tracking-wider text-bull">{p.name}</div>
            <div className="text-3xl font-black">{money(p.price)}</div>
            <div className="text-sm text-zinc-400">{p.duration_value} {p.duration_unit.toLowerCase()}{p.duration_value > 1 ? "s" : ""}{!p.is_active && " · deactivated"}</div>
            <p className="flex-1 text-sm text-zinc-400">{p.description}</p>
            {Number(p.joining_fee) > 0 && <div className="text-xs text-zinc-500">Joining fee {money(p.joining_fee)}</div>}
            {Number(p.discount) > 0 && <div className="text-xs text-zinc-500">Discount {money(p.discount)}</div>}
            {Number(p.tax_percent) > 0 && <div className="text-xs text-zinc-500">Tax {Number(p.tax_percent)}%</div>}
            {canManage && (
              <div className="grid grid-cols-2 gap-2">
                <button className="btn-ghost" onClick={() => setEditing(p)}>Edit</button>
                <button className="btn-ghost text-bull" disabled={removing.busy} onClick={() => {
                  if (window.confirm(`Remove the ${p.name} plan? Memberships already sold on it stay as they are. This cannot be undone.`))
                    removing.run(async () => { await api.post(`/plans/${p.id}/remove`); reload(); });
                }}>Remove</button>
              </div>
            )}
          </div>
        ))}
      </div>
      {data && !data.length && <p className="text-zinc-500">No plans yet.</p>}
      {editing && <PlanForm plan={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); reload(); }} />}
    </Page>
  );
}
