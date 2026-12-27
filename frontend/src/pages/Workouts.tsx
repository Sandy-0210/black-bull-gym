import { useState } from "react";
import { Alert, Field, Page, useAction, useData } from "../components/ui";
import { api } from "../lib/api";
import { day } from "../lib/format";

export function PlanCards({ plans, onDone, onDelete }: { plans: any[]; onDone: (exerciseId: string) => void; onDelete?: (planId: string) => void }) {
  return (
    <>
      {plans.map((p) => (
        <div key={p.id} className="card space-y-3">
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="font-semibold">{p.name}</div>
              <div className="text-xs text-zinc-500">{day(p.start_date)} to {day(p.end_date)} {p.notes && `· ${p.notes}`}</div>
            </div>
            {onDelete && <button className="btn-ghost" onClick={() => window.confirm(`Delete "${p.name}" and its progress?`) && onDelete(p.id)}>Delete</button>}
          </div>
          {p.exercises.map((e: any) => (
            <div key={e.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2 text-sm">
              <span>
                <span className="text-bull">Day {e.day}</span> · {e.name}
                <span className="text-zinc-400"> {[e.sets && `${e.sets} sets`, e.reps && `${e.reps} reps`, e.duration_seconds && `${e.duration_seconds}s`, e.rest_seconds != null && `rest ${e.rest_seconds}s`, e.notes].filter(Boolean).join(" · ")}</span>
              </span>
              <span className="flex items-center gap-2 text-zinc-500">
                {e.completions} done
                <button className="btn-ghost" disabled={e.done_today} onClick={() => onDone(e.id)}>{e.done_today ? "✓ Today" : "Mark done"}</button>
              </span>
            </div>
          ))}
        </div>
      ))}
      {!plans.length && <p className="text-zinc-500">No workout plans yet.</p>}
    </>
  );
}

const blank = { day: "1", name: "", sets: "", reps: "", duration_seconds: "", rest_seconds: "", notes: "" };

function Builder({ memberId, onSaved }: { memberId: string; onSaved: () => void }) {
  const [plan, setPlan] = useState({ name: "", start_date: "", end_date: "", notes: "" });
  const [rows, setRows] = useState([blank]);
  const action = useAction();
  const num = (v: string) => (v === "" ? null : Number(v));
  return (
    <form className="card space-y-3" onSubmit={(e) => {
      e.preventDefault();
      action.run(async () => {
        await api.post(`/training/members/${memberId}/workouts`, {
          ...plan, start_date: plan.start_date || null, end_date: plan.end_date || null,
          exercises: rows.map((r) => ({ name: r.name, notes: r.notes, day: Number(r.day), sets: num(r.sets), reps: num(r.reps), duration_seconds: num(r.duration_seconds), rest_seconds: num(r.rest_seconds) })),
        });
        setPlan({ name: "", start_date: "", end_date: "", notes: "" });
        setRows([blank]);
        onSaved();
      });
    }}>
      <h2 className="font-semibold">New plan</h2>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Plan name"><input required className="input" value={plan.name} onChange={(e) => setPlan({ ...plan, name: e.target.value })} /></Field>
        <Field label="Starts"><input type="date" className="input" value={plan.start_date} onChange={(e) => setPlan({ ...plan, start_date: e.target.value })} /></Field>
        <Field label="Ends"><input type="date" className="input" value={plan.end_date} onChange={(e) => setPlan({ ...plan, end_date: e.target.value })} /></Field>
      </div>
      {rows.map((row, i) => (
        <div key={i} className="grid grid-cols-3 gap-2 sm:grid-cols-[4rem_2fr_1fr_1fr_1fr_1fr_2fr_auto]">
          {([["day", "Day"], ["name", "Exercise"], ["sets", "Sets"], ["reps", "Reps"], ["duration_seconds", "Secs"], ["rest_seconds", "Rest s"], ["notes", "Notes"]] as const).map(([k, label]) => (
            <input key={k} aria-label={label} placeholder={label} className="input" required={k === "name" || k === "day"}
              type={k === "name" || k === "notes" ? "text" : "number"} min={k === "rest_seconds" ? 0 : 1} max={k === "day" ? 7 : undefined}
              value={row[k]} onChange={(e) => setRows(rows.map((r, j) => (j === i ? { ...r, [k]: e.target.value } : r)))} />
          ))}
          <button type="button" className="btn-ghost" disabled={rows.length === 1} onClick={() => setRows(rows.filter((_, j) => j !== i))}>×</button>
        </div>
      ))}
      {action.error && <Alert>{action.error}</Alert>}
      <div className="flex gap-2">
        <button type="button" className="btn-ghost" onClick={() => setRows([...rows, { ...blank, day: rows.at(-1)!.day }])}>Add exercise</button>
        <button className="btn" disabled={action.busy}>Save plan</button>
      </div>
    </form>
  );
}

function MemberPlans({ memberId }: { memberId: string }) {
  const { data, error, reload } = useData<any[]>(`/training/members/${memberId}/workouts`);
  const action = useAction();
  const act = (path: string) => action.run(async () => { await api.post(path); reload(); });
  return (
    <>
      {(error || action.error) && <Alert>{error || action.error}</Alert>}
      <Builder memberId={memberId} onSaved={reload} />
      <PlanCards plans={data ?? []} onDone={(id) => act(`/training/exercises/${id}/done`)} onDelete={(id) => act(`/training/workouts/${id}/delete`)} />
    </>
  );
}

export default function Workouts() {
  const members = useData<any[]>("/training/members");
  const [id, setId] = useState("");
  return (
    <Page title="Workout Plans" error={members.error}>
      <select className="input max-w-md" aria-label="Member" value={id} onChange={(e) => setId(e.target.value)}>
        <option value="">Select a member…</option>
        {members.data?.map((m) => <option key={m.id} value={m.id}>{m.full_name} ({m.member_code})</option>)}
      </select>
      {members.data && !members.data.length && <p className="text-zinc-500">No members to show yet. Trainers see only the members assigned to them.</p>}
      {id && <MemberPlans key={id} memberId={id} />}
    </Page>
  );
}
