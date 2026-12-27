import { useState } from "react";
import { useMe } from "../App";
import { Alert, Page, useAction } from "../components/ui";
import { api } from "../lib/api";

export default function Assistant() {
  const isOwner = useMe().roles.includes("OWNER");
  const [turns, setTurns] = useState<{ role: "user" | "assistant"; text: string }[]>([]);
  const [question, setQuestion] = useState("");
  const action = useAction();
  const ask = (text: string) => action.run(async () => {
    const { answer } = await api.post("/assistant/ask", { question: text, history: turns.slice(-10) });
    setTurns((t) => [...t, { role: "user", text }, { role: "assistant", text: answer }]);
    setQuestion("");
  });
  const examples = ["Which members expire this week?", "Who has not visited in 15 days?", "Show members with outstanding payments",
    ...(isOwner ? ["What is this month's revenue?", "Give me today's business summary"] : [])];
  return (
    <Page title="AI Assistant">
      <p className="text-sm text-zinc-400">Read-only. Member names, IDs, plans, dates and balances needed to answer are sent to Anthropic's Claude; phone numbers and medical notes are not. Check important figures against Reports.</p>
      <div className="flex flex-wrap gap-2">{examples.map((e) => <button key={e} className="btn-ghost" disabled={action.busy} onClick={() => ask(e)}>{e}</button>)}</div>
      <div className="space-y-3" aria-live="polite">
        {turns.map((t, i) => <div key={i} className={`card whitespace-pre-wrap text-sm ${t.role === "user" ? "ml-auto max-w-lg border-bull/50" : "max-w-3xl"}`}>{t.text}</div>)}
        {action.busy && <p className="text-sm text-zinc-500">Looking it up…</p>}
      </div>
      {action.error && <Alert>{action.error}</Alert>}
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); ask(question); }}>
        <input className="input" required minLength={2} maxLength={1000} aria-label="Question" placeholder="Ask about members, renewals or payments" value={question} onChange={(e) => setQuestion(e.target.value)} />
        <button className="btn" disabled={action.busy}>Ask</button>
      </form>
    </Page>
  );
}
