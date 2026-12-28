import { BillButton } from "../components/bill";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useMe } from "../App";
import { Alert, Badge, Field, Modal, Page, Table, useAction, useData } from "../components/ui";
import { api } from "../lib/api";
import { day, money, words } from "../lib/format";

export function PaymentActions({ payment, onDone, onRefunded }: { payment: any; onDone: () => void; onRefunded: (message: string) => void }) {
  const canManage = useMe().roles.some((r) => r === "OWNER" || r === "RECEPTIONIST");
  const action = useAction();
  const [refund, setRefund] = useState(false);
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const decide = (verb: string) => {
    if (window.confirm(`${words(verb)} this payment of ${money(payment.amount)}?`))
      action.run(async () => { await api.post(`/payments/${payment.id}/${verb}`); onDone(); });
  };
  return (
    <div className="flex flex-wrap items-center justify-end gap-2">
      {action.error && !refund && <span className="text-xs text-red-400">{action.error}</span>}
      {payment.status === "PENDING" && (
        <>
          <button className="btn" disabled={action.busy} onClick={() => decide("verify")}>Verify</button>
          <button className="btn-ghost" disabled={action.busy} onClick={() => decide("reject")}>Reject</button>
        </>
      )}
      {payment.status === "VERIFIED" && (
        <>
          <button className="btn-ghost" onClick={() => action.run(() => api.download(`/payments/${payment.id}/receipt.pdf`, `${payment.receipt_number}.pdf`))}>Receipt</button>
          <BillButton paymentId={payment.id} />
          {canManage && <button className="btn-ghost" onClick={() => setRefund(true)}>Refund</button>}
        </>
      )}
      {refund && (
        <Modal title="Record a refund" onClose={() => setRefund(false)}>
          <form className="space-y-3" onSubmit={(e) => {
            e.preventDefault();
            action.run(async () => { await api.post(`/payments/${payment.id}/refunds/new`, { amount, reason }); setRefund(false); onRefunded(`Successfully refunded ${money(amount)}.`); onDone(); });
          }}>
            <p className="text-sm text-zinc-300">This records money you have returned. It does not send money or cancel the membership.</p>
            <Field label="Amount"><input type="number" min="0.01" max={Number(payment.amount)} step="0.01" required className="input" value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
            <Field label="Reason"><input required minLength={3} className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
            {action.error && <Alert>{action.error}</Alert>}
            <button className="btn w-full" disabled={action.busy}>Record refund</button>
          </form>
        </Modal>
      )}
    </div>
  );
}

export default function Payments() {
  const [status, setStatus] = useState("");
  const [notice, setNotice] = useState("");
  const { data, error, reload } = useData<any[]>(`/payments?limit=1000${status ? `&status=${status}` : ""}`);
  return (
    <Page title="Payments" error={error}>
      {notice && <Alert tone="info">{notice}</Alert>}
      <div className="flex gap-2">
        {["", "PENDING", "VERIFIED", "REJECTED"].map((s) => <button key={s} className={status === s ? "btn" : "btn-ghost"} onClick={() => setStatus(s)}>{s ? words(s) : "All"}</button>)}
      </div>
      <Table head={["Date", "Member", "Receipt", "Amount", "Method", "Reference", "Status", ""]} empty={data ? "No payments." : "Loading…"}
        rows={(data ?? []).map((p) => [
          day(p.payment_date), <Link to={`/members/${p.member_id}`} className="hover:text-bull">{p.member_name}</Link>,
          p.receipt_number ?? "—", money(p.amount), words(p.method), p.transaction_reference ?? "—", <Badge value={p.status} />,
          <PaymentActions payment={p} onDone={reload} onRefunded={setNotice} />,
        ])} />
    </Page>
  );
}
