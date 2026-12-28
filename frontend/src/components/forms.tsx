import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { useMe } from "../App";
import { api, newKey } from "../lib/api";
import { money } from "../lib/format";
import { Alert, Field, Modal, useAction, useData } from "./ui";
import { BillButton } from "./bill";

const memberSchema = z.object({
  full_name: z.string().trim().min(1, "Required").max(120),
  phone: z.string().trim().min(8, "Enter a phone number"),
  same_whatsapp: z.boolean(),
  whatsapp_number: z.string().trim(),
  email: z.union([z.literal(""), z.email("Invalid email")]),
  date_of_birth: z.string().min(1, "Required"),
  gender: z.enum(["Male", "Female", "Other"], "Select one"),
  address: z.string().trim().min(1, "Required").max(500),
  emergency_contact: z.string().max(200),
  admin_notes: z.string().max(4000),
  medical_notes: z.string().max(4000),
  medical_consent: z.boolean(),
  whatsapp_opt_in: z.boolean(),
  marketing_opt_in: z.boolean(),
}).refine((v) => !v.medical_notes || v.medical_consent, { path: ["medical_notes"], message: "Record consent first" })
  .refine((v) => v.same_whatsapp || v.whatsapp_number.length >= 8, { path: ["whatsapp_number"], message: "Enter the WhatsApp number" });

const GENDERS = ["Male", "Female", "Other"] as const;

export function MemberForm({ member, onClose, onSaved }: { member?: any; onClose: () => void; onSaved: (m: any) => void }) {
  const me = useMe();
  const canManage = me.roles.some((r) => r === "OWNER" || r === "RECEPTIONIST");
  const { error, busy, run } = useAction();
  const { register, handleSubmit, watch, formState: { errors } } = useForm({
    resolver: zodResolver(memberSchema),
    defaultValues: {
      full_name: member?.full_name ?? "", phone: member?.phone ?? "",
      same_whatsapp: !member?.whatsapp_number || member.whatsapp_number === member.phone,
      whatsapp_number: member && member.whatsapp_number !== member.phone ? member.whatsapp_number ?? "" : "",
      email: member?.email ?? "", date_of_birth: member?.date_of_birth ?? "",
      gender: GENDERS.find((g) => g.toLowerCase() === member?.gender?.toLowerCase()) ?? ("" as (typeof GENDERS)[number]),
      address: member?.address ?? "", emergency_contact: member?.emergency_contact ?? "",
      admin_notes: member?.admin_notes ?? "", medical_notes: member?.medical_notes ?? "",
      medical_consent: member ? member.medical_consent ?? false : true,
      whatsapp_opt_in: member ? member.whatsapp_opt_in ?? false : true,
      marketing_opt_in: member ? member.marketing_opt_in ?? false : true,
    },
  });
  const save = handleSubmit((values) => run(async () => {
    const { same_whatsapp, ...fields } = values;
    const body: Record<string, unknown> = { ...fields };
    if (same_whatsapp) body.whatsapp_number = null; // the server then uses the phone number
    for (const k of ["whatsapp_number", "email"]) body[k] = body[k] || null;
    if (!canManage) { delete body.medical_notes; delete body.medical_consent; }
    onSaved(member ? await api.put(`/members/${member.id}`, body) : await api.post("/members", body));
  }));
  const input = (name: keyof z.infer<typeof memberSchema>, label: string, type = "text", wide = false) => (
    <Field label={label} error={errors[name]?.message as string | undefined} wide={wide}><input type={type} className="input" {...register(name)} /></Field>
  );
  return (
    <Modal title={member ? "Edit member" : "Add member"} onClose={onClose}>
      <form onSubmit={save} className="grid gap-3 sm:grid-cols-2">
        {input("full_name", "Full name", "text", true)}
        {input("phone", "Phone", "tel", true)}
        <label className="flex items-center gap-2 text-sm sm:col-span-2"><input type="checkbox" {...register("same_whatsapp")} /> WhatsApp is on the same number</label>
        {!watch("same_whatsapp") && input("whatsapp_number", "WhatsApp number", "tel", true)}
        {input("date_of_birth", "Date of birth", "date")}
        <Field label="Gender" error={errors.gender?.message}>
          <select className="input" {...register("gender")}>
            <option value="">Select</option>
            {GENDERS.map((g) => <option key={g}>{g}</option>)}
          </select>
        </Field>
        {input("email", "Email (optional)", "email")}
        {input("emergency_contact", "Emergency contact (optional)")}
        {input("address", "Address", "text", true)}
        <Field label="Admin notes" wide><textarea className="input" rows={2} {...register("admin_notes")} /></Field>
        {canManage && (
          <>
            <Field label="Medical / fitness notes (owner only)" error={errors.medical_notes?.message as string | undefined} wide>
              <textarea className="input" rows={2} {...register("medical_notes")} />
            </Field>
            {member && <label className="flex items-center gap-2 text-sm sm:col-span-2"><input type="checkbox" {...register("medical_consent")} /> Member consented to storing these notes</label>}
          </>
        )}
        {member && (
          <>
            <label className="flex items-center gap-2 text-sm sm:col-span-2"><input type="checkbox" {...register("whatsapp_opt_in")} /> Member agreed to receive WhatsApp messages</label>
            <label className="flex items-center gap-2 text-sm sm:col-span-2"><input type="checkbox" {...register("marketing_opt_in")} /> Also agreed to receive offers and promotions</label>
          </>
        )}
        <div className="space-y-3 sm:col-span-2">
          {error && <Alert>{error}</Alert>}
          <button className="btn w-full" disabled={busy}>{busy ? "Saving…" : "Save member"}</button>
        </div>
      </form>
    </Modal>
  );
}

/** Choose a plan, then (optionally) take the payment straight away. */
export function RenewForm({ member, onClose, onDone }: { member: any; onClose: () => void; onDone: () => void }) {
  const me = useMe();
  const canManage = me.roles.some((r) => r === "OWNER" || r === "RECEPTIONIST");
  const plans = useData<any[]>("/plans");
  const [planId, setPlanId] = useState("");
  const [start, setStart] = useState("");
  const [discount, setDiscount] = useState("");
  const [key] = useState(newKey);
  const [sub, setSub] = useState<any>(null);
  const { error, busy, run } = useAction();
  if (sub && sub.status === "PENDING_PAYMENT")
    return <PaymentForm subscription={sub} onClose={() => { onDone(); onClose(); }} onDone={onDone} />;
  return (
    <Modal title={`Membership for ${member.full_name}`} onClose={onClose}>
      <form className="space-y-3" onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          const created = await api.post("/subscriptions", {
            member_id: member.id, plan_id: planId, idempotency_key: key,
            start_date: start || null, extra_discount: discount || 0,
          });
          onDone();
          if (created.status === "PENDING_PAYMENT") setSub(created); else onClose();
        });
      }}>
        <Field label="Plan">
          <select className="input" required value={planId} onChange={(e) => setPlanId(e.target.value)}>
            <option value="">Select a plan</option>
            {plans.data?.filter((p) => p.is_active).map((p) => (
              <option key={p.id} value={p.id}>{p.name} — {money(p.price)} / {p.duration_value} {p.duration_unit.toLowerCase()}(s)</option>
            ))}
          </select>
        </Field>
        {canManage && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Start date (optional)"><input type="date" className="input" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
            <Field label="Extra discount"><input type="number" min="0" step="0.01" className="input" value={discount} onChange={(e) => setDiscount(e.target.value)} /></Field>
          </div>
        )}
        <p className="text-sm text-zinc-400">A live membership is extended from its current expiry date. It activates once payment is verified.</p>
        {(error || plans.error) && <Alert>{error || plans.error}</Alert>}
        <button className="btn w-full" disabled={busy || !planId}>Continue to payment</button>
      </form>
    </Modal>
  );
}

export function PaymentForm({ subscription, onClose, onDone }: { subscription: any; onClose: () => void; onDone: () => void }) {
  const [amount, setAmount] = useState(String(Number(subscription.balance)));
  const [method, setMethod] = useState("CASH");
  const [reference, setReference] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [notes, setNotes] = useState("");
  const [key] = useState(newKey);
  const [paid, setPaid] = useState<any>(null);
  const { error, busy, run } = useAction();
  if (paid) {
    const close = () => { onDone(); onClose(); };
    return (
      <Modal title="Payment received" onClose={close}>
        <div className="space-y-3 text-center">
          <p className="text-sm text-zinc-300">{money(paid.amount)} recorded · bill {paid.receipt_number}</p>
          <div className="flex flex-wrap justify-center gap-2"><BillButton paymentId={paid.id} className="btn" eager /><button className="btn-ghost" onClick={close}>Done</button></div>
        </div>
      </Modal>
    );
  }
  return (
    <Modal title="Record payment" onClose={onClose}>
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          const payment = await api.post("/payments", {
            subscription_id: subscription.id, amount, method, transaction_reference: reference || null,
            funds_confirmed: confirmed, notes, idempotency_key: key,
          });
          // Stay open to offer the bill; the page refreshes when this closes.
          if (payment.status === "VERIFIED") return setPaid(payment);
          onDone();
          onClose();
        });
      }}>
        <p className="text-sm text-zinc-300 sm:col-span-2">{subscription.plan_name}: balance due <b>{money(subscription.balance)}</b>. Partial payments are allowed.</p>
        <Field label="Amount"><input type="number" min="0.01" step="0.01" max={Number(subscription.balance)} required className="input" value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
        <Field label="Method">
          <select className="input" value={method} onChange={(e) => setMethod(e.target.value)}>
            <option value="CASH">Cash</option><option value="UPI">UPI</option><option value="BANK_TRANSFER">Bank transfer</option><option value="CARD">Card</option>
          </select>
        </Field>
        {method !== "CASH" && (
          <>
            <Field label="Transaction reference" wide><input required className="input" value={reference} onChange={(e) => setReference(e.target.value)} /></Field>
            <label className="flex items-center gap-2 text-sm sm:col-span-2">
              <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
              I have checked the money arrived (otherwise it stays pending)
            </label>
          </>
        )}
        <Field label="Notes" wide><input className="input" value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
        <div className="space-y-3 sm:col-span-2">
          {error && <Alert>{error}</Alert>}
          <button className="btn w-full" disabled={busy}>Save payment</button>
        </div>
      </form>
    </Modal>
  );
}
