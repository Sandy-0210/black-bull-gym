import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useMe } from "../App";
import { Alert, Badge, Page, useAction, useData } from "../components/ui";
import { api } from "../lib/api";
import { clock, day, money, words } from "../lib/format";

const tooltip = { contentStyle: { background: "#141417", border: "1px solid #27272c", borderRadius: 8 }, cursor: { fill: "#ffffff0a" } };

function Chart({ title, data, x, series }: { title: string; data: any[]; x: string; series: [string, string, string][] }) {
  return (
    <section className="card">
      <h2 className="mb-3 text-sm font-semibold text-zinc-300">{title}</h2>
      <ResponsiveContainer width="100%" height={220}>
        <BarChart data={data} margin={{ left: -10 }}>
          <CartesianGrid stroke="#27272c" vertical={false} />
          <XAxis dataKey={x} stroke="#71717a" fontSize={11} tickLine={false} />
          <YAxis stroke="#71717a" fontSize={11} tickLine={false} axisLine={false} allowDecimals={false} />
          <Tooltip {...tooltip} />
          {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} />}
          {series.map(([key, name, fill]) => <Bar key={key} dataKey={key} name={name} fill={fill} radius={[4, 4, 0, 0]} />)}
        </BarChart>
      </ResponsiveContainer>
    </section>
  );
}

function List({ title, items, empty }: { title: string; items: React.ReactNode[]; empty: string }) {
  return (
    <section className="card">
      <h2 className="mb-3 text-sm font-semibold text-zinc-300">{title}</h2>
      {items.length ? <ul className="space-y-3 text-sm">{items.map((item, i) => <li key={i} className="flex items-center justify-between gap-3">{item}</li>)}</ul>
        : <p className="text-sm text-zinc-500">{empty}</p>}
    </section>
  );
}

export default function Dashboard() {
  const isOwner = useMe().roles.includes("OWNER");
  const { data, error } = useData("/dashboard");
  const alerts = useData<any[]>("/notifications");
  const dismiss = useAction();
  if (!data) return <Page title="Dashboard" error={error}>{!error && <p className="text-zinc-500">Loading…</p>}</Page>;
  const k = data.kpis;
  const cards: [string, React.ReactNode, string?][] = [
    ["Total members", k.total_members, "/members"], ["Active members", k.active_members],
    ["Expiring in 7 days", k.expiring_7_days, "/renewals"], ["Expiring today", k.expiring_today, "/renewals"],
    ["Expired", k.expired, "/renewals"], ["New this month", k.new_this_month],
    ["Attendance today", k.attendance_today, "/attendance"],
    ...(isOwner ? [["Revenue this month", money(k.monthly_revenue), "/payments"] as [string, React.ReactNode, string]] : []),
    ["Pending payments", money(k.pending_payments), "/subscriptions"],
    ["Reminders sent (month)", k.whatsapp_sent, "/reminders"], ["Failed messages (month)", k.whatsapp_failed, "/reminders"],
  ];
  const member = (m: any) => (
    <>
      <Link to={`/members/${m.id}`} className="min-w-0 truncate hover:text-bull">{m.full_name} <span className="text-zinc-500">{m.member_code}</span></Link>
      <span className="flex shrink-0 items-center gap-2 text-zinc-400">{day(m.expiry_date)} <Badge value={m.status} /></span>
    </>
  );
  return (
    <Page title="Dashboard" error={error}>
      {!!alerts.data?.length && (
        <Alert>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{alerts.data.length} unread alert(s). Latest: {alerts.data[0].body}</span>
            <button className="btn-ghost" onClick={() => dismiss.run(async () => { await api.post("/notifications/read"); alerts.reload(); })}>Mark read</button>
          </div>
        </Alert>
      )}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
        {cards.map(([label, value, to]) => {
          const body = <><div className="text-xs uppercase tracking-wide text-zinc-500">{label}</div><div className="mt-2 text-2xl font-bold">{value}</div></>;
          return to ? <Link key={label} to={to} className="card hover:border-bull">{body}</Link> : <div key={label} className="card">{body}</div>;
        })}
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        {isOwner && <Chart title="Monthly revenue (₹)" data={data.monthly} x="month" series={[["revenue", "Revenue", "#dc2626"]]} />}
        <Chart title="Member registrations" data={data.monthly} x="month" series={[["registrations", "Registrations", "#dc2626"]]} />
        <Chart title="Activations: new vs renewals" data={data.monthly} x="month" series={[["new", "New", "#dc2626"], ["renewals", "Renewals", "#a1a1aa"]]} />
        <Chart title="Daily attendance (14 days)" data={data.daily_attendance} x="day" series={[["visits", "Visits", "#dc2626"]]} />
        <Chart title="Expiry trend (next 6 months)" data={data.expiry_trend} x="month" series={[["expiring", "Expiring", "#dc2626"]]} />
        <Chart title="Retention: % of ended memberships renewed" data={data.retention} x="month" series={[["rate", "Renewed %", "#dc2626"]]} />
        <Chart title="Active members by plan" data={data.plan_distribution} x="name" series={[["value", "Members", "#dc2626"]]} />
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <List title="Upcoming renewals" empty="No memberships expiring soon." items={data.upcoming_renewals.map(member)} />
        <List title="Needs follow-up (expired)" empty="No lapsed members." items={data.follow_up.map(member)} />
        <List title="Recently registered" empty="No members yet." items={data.recent_members.map(member)} />
        <List title="Recent payments" empty="No payments yet." items={data.recent_payments.map((p: any) => (
          <><span>{p.member_name}</span><span className="flex items-center gap-2 text-zinc-400">{money(p.amount)} · {words(p.method)} <Badge value={p.status} /></span></>
        ))} />
        <List title="Failed WhatsApp messages" empty="None." items={data.failed_messages.map((f: any) => (
          <><span>{words(f.key)}</span><Link to="/reminders" className="truncate text-zinc-400">{f.body}</Link></>
        ))} />
        <List title="Today's check-ins" empty="No check-ins yet today." items={data.todays_checkins.map((c: any) => (
          <><span>{c.member_name}</span><span className="text-zinc-400">{clock(c.at)}</span></>
        ))} />
      </div>
    </Page>
  );
}
