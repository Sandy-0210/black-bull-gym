import jsQR from "jsqr";
import { useEffect, useRef, useState } from "react";
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Link } from "react-router-dom";
import { Alert, Page, Table, useAction, useData } from "../components/ui";
import { api } from "../lib/api";
import { clock, day } from "../lib/format";

const ACTIONS: Record<string, string> = { CHECKED_IN: "checked in", CHECKED_OUT: "checked out", ALREADY_IN: "is already checked in" };

function Scanner({ onScan }: { onScan: (code: string) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const callback = useRef(onScan);
  callback.current = onScan;
  const [error, setError] = useState("");
  useEffect(() => {
    let stream: MediaStream | null = null, frame = 0, stopped = false, last = "", lastAt = 0;
    const canvas = document.createElement("canvas");
    const tick = () => {
      const v = video.current;
      if (v && v.videoWidth) {
        canvas.width = v.videoWidth; canvas.height = v.videoHeight;
        const g = canvas.getContext("2d", { willReadFrequently: true })!;
        g.drawImage(v, 0, 0);
        const found = jsQR(g.getImageData(0, 0, canvas.width, canvas.height).data, canvas.width, canvas.height);
        if (found?.data && (found.data !== last || Date.now() - lastAt > 8000)) {
          last = found.data; lastAt = Date.now();
          callback.current(found.data);
        }
      }
      frame = requestAnimationFrame(tick);
    };
    navigator.mediaDevices?.getUserMedia({ video: { facingMode: "environment" } }).then((s) => {
      if (stopped) return s.getTracks().forEach((t) => t.stop());
      stream = s;
      video.current!.srcObject = s;
      video.current!.play();
      frame = requestAnimationFrame(tick);
    }, () => setError("Camera access was not allowed."));
    if (!navigator.mediaDevices) setError("The camera needs HTTPS or localhost.");
    return () => { stopped = true; cancelAnimationFrame(frame); stream?.getTracks().forEach((t) => t.stop()); };
  }, []);
  return error ? <Alert>{error}</Alert> : <video ref={video} muted playsInline className="mx-auto w-full max-w-sm rounded-lg" />;
}

export default function Attendance() {
  const [date, setDate] = useState("");
  const [q, setQ] = useState("");
  const [scanning, setScanning] = useState(false);
  const [note, setNote] = useState("");
  const visits = useData<any[]>(`/attendance${date ? `?day=${date}` : ""}`);
  const found = useData(`/members?limit=6&q=${encodeURIComponent(q)}`);
  const insights = useData("/attendance/insights");
  const action = useAction();
  const refresh = () => { visits.reload(); insights.reload(); };
  const act = (path: string) => action.run(async () => { await api.post(path); setQ(""); refresh(); });
  const scan = (code: string) => {
    setNote("");
    action.run(async () => { const r = await api.post("/attendance/qr", { code }); setNote(`${r.member} ${ACTIONS[r.action]}.`); refresh(); });
  };
  const data = insights.data;
  return (
    <Page title="Attendance" error={visits.error} actions={<button className="btn" onClick={() => setScanning(!scanning)}>{scanning ? "Stop scanner" : "Scan QR"}</button>}>
      {note && <Alert tone="info">{note}</Alert>}
      {scanning && <div className="card"><Scanner onScan={scan} /></div>}
      <div className="card space-y-3">
        <input className="input" placeholder="Check in: type a name, phone or member ID" value={q} onChange={(e) => setQ(e.target.value)} />
        {q && found.data?.items.map((m: any) => (
          <div key={m.id} className="flex items-center justify-between text-sm">
            <span>{m.full_name} <span className="text-zinc-500">{m.member_code}</span></span>
            <button className="btn" disabled={action.busy} onClick={() => act(`/attendance/check-in/${m.id}`)}>Check in</button>
          </div>
        ))}
        {action.error && <Alert>{action.error}</Alert>}
      </div>
      <input type="date" aria-label="Attendance date" className="input max-w-48" value={date} onChange={(e) => setDate(e.target.value)} />
      <Table head={["Member", "Check in", "Check out", "Method", ""]} empty="No visits for this day."
        rows={(visits.data ?? []).map((v) => [
          `${v.member_name} (${v.member_code})`, clock(v.check_in_at), clock(v.check_out_at), v.method === "QR" ? "QR" : "Manual",
          !v.check_out_at && <button className="btn-ghost" onClick={() => act(`/attendance/${v.id}/check-out`)}>Check out</button>,
        ])} />
      {data && (
        <div className="grid gap-4 xl:grid-cols-2">
          <section className="card">
            <h2 className="mb-3 text-sm font-semibold">Peak hours (30 days) · {data.month_visits} visits this month</h2>
            <ResponsiveContainer width="100%" height={200}>
              <BarChart data={data.peak_hours}><XAxis dataKey="hour" stroke="#71717a" fontSize={11} /><YAxis allowDecimals={false} stroke="#71717a" fontSize={11} />
                <Tooltip contentStyle={{ background: "#141417", border: "1px solid #27272c" }} cursor={{ fill: "#ffffff0a" }} /><Bar dataKey="visits" name="Visits" fill="#dc2626" radius={[4, 4, 0, 0]} /></BarChart>
            </ResponsiveContainer>
          </section>
          <section className="card text-sm">
            <h2 className="mb-3 font-semibold">Most frequent visitors (30 days)</h2>
            {data.frequent.map((f: any) => <div key={f.name} className="flex justify-between py-1"><span>{f.name}</span><span className="text-zinc-400">{f.visits}</span></div>)}
          </section>
          <section className="card text-sm xl:col-span-2">
            <h2 className="mb-3 font-semibold">Not seen for {data.inactive_after_days}+ days</h2>
            {data.inactive.map((m: any) => <div key={m.id} className="flex justify-between py-1"><Link className="hover:text-bull" to={`/members/${m.id}`}>{m.full_name}</Link><span className="text-zinc-400">{m.last_visit ? day(m.last_visit) : "never visited"}</span></div>)}
            {!data.inactive.length && <span className="text-zinc-500">Nobody.</span>}
          </section>
        </div>
      )}
    </Page>
  );
}
