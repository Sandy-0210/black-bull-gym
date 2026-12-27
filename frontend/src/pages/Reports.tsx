import { Download } from "lucide-react";
import { useState } from "react";
import { Field, Page, useAction, useData } from "../components/ui";
import { api } from "../lib/api";

const REPORTS = [
  ["daily_collection", "Daily collection", "Collected, refunded and net per day."],
  ["monthly_revenue", "Monthly revenue", "Totals per month."],
  ["payments", "Payments", "Every payment in the date range."],
  ["refunds", "Refunds", "Money returned in the date range."],
  ["active", "Active memberships", "Members covered today."],
  ["expired", "Expired memberships", "Members who have lapsed."],
  ["expiring", "Upcoming renewals", "Expiry date falls in the range; set a future end date."],
  ["renewal_conversion", "Renewal conversion", "Of memberships ending in the range, how many renewed."],
  ["registrations", "Registrations", "Members who joined in the range."],
  ["attendance", "Attendance", "Check-ins and check-outs."],
  ["trainers", "Trainers", "Assigned members and sessions."],
];

export default function Reports() {
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [plan, setPlan] = useState("");
  const plans = useData<any[]>("/plans");
  const action = useAction();
  const query = new URLSearchParams({ ...(start && { start }), ...(end && { end }), ...(plan && { plan_id: plan }) }).toString();
  return (
    <Page title="Reports" error={action.error}>
      <div className="flex flex-wrap gap-3">
        <Field label="From (default: 1st of month)"><input type="date" className="input" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label="To (default: today)"><input type="date" className="input" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
        <Field label="Membership plan"><select className="input" value={plan} onChange={(e) => setPlan(e.target.value)}><option value="">All plans</option>{plans.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {REPORTS.map(([key, title, text]) => (
          <div key={key} className="card flex flex-col gap-3">
            <h2 className="font-semibold">{title}</h2>
            <p className="flex-1 text-sm text-zinc-400">{text}</p>
            <div className="flex gap-2">
              {[["pdf", "PDF"], ["xlsx", "Excel"], ["csv", "CSV"]].map(([ext, label]) => (
                <button key={ext} className="btn-ghost" onClick={() => action.run(() => api.download(`/reports/${key}.${ext}?${query}`, `${key}.${ext}`))}><Download size={14} /> {label}</button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </Page>
  );
}
