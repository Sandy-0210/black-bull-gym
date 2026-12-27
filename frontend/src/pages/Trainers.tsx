import { Plus } from "lucide-react";
import { useState } from "react";
import { useMe } from "../App";
import { LoginDialog } from "../components/extras";
import { Alert, Badge, Field, Modal, Page, Table, useAction, useData } from "../components/ui";
import { api } from "../lib/api";
import { stamp } from "../lib/format";

function TrainerForm({ trainer, onClose, onSaved }: { trainer: any; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({
    name: trainer.name ?? "", phone: trainer.phone ?? "", email: trainer.email ?? "", specialisation: trainer.specialisation ?? "",
    joining_date: trainer.joining_date ?? "", availability: trainer.availability ?? "", compensation: trainer.compensation ?? "",
  });
  const action = useAction();
  const field = (k: keyof typeof f, label: string, type = "text") => (
    <Field label={label}><input type={type} required={k === "name"} className="input" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>
  );
  return (
    <Modal title={trainer.id ? "Edit trainer" : "Add trainer"} onClose={onClose}>
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={(e) => {
        e.preventDefault();
        const body = { ...f, joining_date: f.joining_date || null, compensation: f.compensation === "" ? null : f.compensation };
        action.run(async () => { await (trainer.id ? api.put(`/trainers/${trainer.id}`, body) : api.post("/trainers", body)); onSaved(); });
      }}>
        {field("name", "Name")}{field("phone", "Phone")}{field("email", "Email")}{field("specialisation", "Specialisation")}
        {field("joining_date", "Joining date", "date")}{field("compensation", "Monthly pay (owner only)", "number")}
        <div className="sm:col-span-2">{field("availability", "Availability, e.g. Mon–Sat 6–11 am")}</div>
        {action.error && <div className="sm:col-span-2"><Alert>{action.error}</Alert></div>}
        <button className="btn sm:col-span-2" disabled={action.busy}>Save</button>
      </form>
    </Modal>
  );
}

export default function Trainers() {
  const me = useMe();
  const isOwner = me.roles.includes("OWNER");
  const canBook = isOwner || me.roles.includes("TRAINER");
  const trainers = useData<any[]>("/trainers");
  const sessions = useData<any[]>("/sessions");
  const members = useData(isOwner ? "/members?limit=500" : "/training/members");
  const people: any[] = members.data?.items ?? members.data ?? [];
  const [editing, setEditing] = useState<any>(null);
  const [login, setLogin] = useState<any>(null);
  const [booking, setBooking] = useState({ trainer_id: "", member_id: "", starts_at: "", duration_minutes: 60, notes: "" });
  const action = useAction();
  const post = (path: string, body: object, after: () => void) => action.run(async () => { await api.post(path, body); after(); });
  const picked = trainers.data?.find((t) => t.id === booking.trainer_id) ?? (trainers.data?.length === 1 ? trainers.data[0] : null);
  return (
    <Page title="Trainers" error={trainers.error || action.error} actions={isOwner && <button className="btn" onClick={() => setEditing({})}><Plus size={16} /> Add trainer</button>}>
      <div className="grid gap-4 xl:grid-cols-2">
        {trainers.data?.map((t) => (
          <div key={t.id} className="card space-y-3">
            <div className="flex items-start justify-between">
              <div>
                <div className="font-semibold">{t.name}</div>
                <div className="text-sm text-zinc-400">{[t.specialisation, t.availability, t.phone].filter(Boolean).join(" · ")}</div>
              </div>
              {isOwner && (
                <div className="flex gap-2">
                  {!t.has_login && <button className="btn-ghost" onClick={() => setLogin(t)}>Create login</button>}
                  <button className="btn-ghost" onClick={() => setEditing(t)}>Edit</button>
                </div>
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              {t.members.map((m: any) => (
                <span key={m.id} className="rounded-full bg-white/5 px-3 py-1 text-xs">
                  {m.full_name}
                  {isOwner && <button aria-label={`Unassign ${m.full_name}`} className="ml-2 cursor-pointer text-zinc-500 hover:text-red-400" onClick={() => post(`/trainers/${t.id}/unassign`, { member_id: m.id }, trainers.reload)}>×</button>}
                </span>
              ))}
              {!t.members.length && <span className="text-sm text-zinc-500">No members assigned.</span>}
            </div>
            {isOwner && (
              <select className="input" aria-label={`Assign a member to ${t.name}`} value="" onChange={(e) => post(`/trainers/${t.id}/assign`, { member_id: e.target.value }, trainers.reload)}>
                <option value="">Assign a member…</option>
                {people.map((m) => <option key={m.id} value={m.id}>{m.full_name} ({m.member_code})</option>)}
              </select>
            )}
          </div>
        ))}
      </div>
      {trainers.data && !trainers.data.length && <p className="text-zinc-500">No trainers yet.</p>}
      <h2 className="font-semibold">Training sessions</h2>
      {canBook && (
        <form className="card flex flex-wrap items-end gap-3" onSubmit={(e) => {
          e.preventDefault();
          post("/sessions", { ...booking, trainer_id: picked?.id, starts_at: new Date(booking.starts_at).toISOString() },
            () => { setBooking({ ...booking, starts_at: "", notes: "" }); sessions.reload(); });
        }}>
          <Field label="Trainer"><select required className="input" value={picked?.id ?? ""} onChange={(e) => setBooking({ ...booking, trainer_id: e.target.value })}><option value="">Select</option>{trainers.data?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></Field>
          <Field label="Member"><select required className="input" value={booking.member_id} onChange={(e) => setBooking({ ...booking, member_id: e.target.value })}><option value="">Select</option>{people.map((m) => <option key={m.id} value={m.id}>{m.full_name}</option>)}</select></Field>
          <Field label="Start"><input required type="datetime-local" className="input" value={booking.starts_at} onChange={(e) => setBooking({ ...booking, starts_at: e.target.value })} /></Field>
          <Field label="Minutes"><input type="number" min={15} max={480} className="input w-24" value={booking.duration_minutes} onChange={(e) => setBooking({ ...booking, duration_minutes: Number(e.target.value) })} /></Field>
          <button className="btn" disabled={action.busy}>Book</button>
        </form>
      )}
      <Table head={["When", "Trainer", "Member", "Minutes", "Status", ""]} empty="No sessions booked."
        rows={(sessions.data ?? []).map((s) => [
          stamp(s.starts_at), s.trainer_name, s.member_name, s.duration_minutes, <Badge value={s.status} />,
          canBook && s.status === "SCHEDULED" && (
            <div className="flex justify-end gap-2">
              <button className="btn-ghost" onClick={() => post(`/sessions/${s.id}/status`, { status: "COMPLETED" }, sessions.reload)}>Done</button>
              <button className="btn-ghost" onClick={() => post(`/sessions/${s.id}/status`, { status: "CANCELLED" }, sessions.reload)}>Cancel</button>
            </div>
          ),
        ])} />
      {editing && <TrainerForm trainer={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); trainers.reload(); }} />}
      {login && <LoginDialog path={`/trainers/${login.id}/login`} name={login.name} onClose={() => setLogin(null)} onDone={trainers.reload} />}
    </Page>
  );
}
