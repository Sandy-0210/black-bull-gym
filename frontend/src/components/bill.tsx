import { MessageCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { useAction } from "./ui";

// Browsers that can hand a real file to another app (WhatsApp) through the system share menu.
// On the gym's own computer the server copies the PDF instead, which keeps the member's chat preselected.
const canShareFiles = !["localhost", "127.0.0.1"].includes(window.location.hostname)
  && Boolean(navigator.canShare?.({ files: [new File([""], "bill.pdf", { type: "application/pdf" })] }));

type Bill = { file: File; text: string };

/**
 * Sends a bill PDF on WhatsApp. Where the browser can share files the PDF is attached automatically
 * and staff pick the chat; otherwise the member's chat opens and the PDF is attached by hand.
 */
export function BillButton({ paymentId, className = "btn-ghost", eager = false }:
  { paymentId: string; className?: string; eager?: boolean }) {
  const action = useAction();
  const [hint, setHint] = useState("");
  const [shared, setShared] = useState(false);
  const pending = useRef<Promise<Bill> | null>(null);

  // Fetched ahead where possible: the share menu only opens shortly after a click.
  const prepare = () => {
    pending.current ??= (async () => {
      const { text, filename } = await api.post(`/whatsapp/bill/${paymentId}?preview=true`);
      const blob = await api.blob(`/payments/${paymentId}/receipt.pdf`);
      return { text, file: new File([blob], filename, { type: "application/pdf" }) };
    })();
    pending.current.catch(() => { pending.current = null; });
    return pending.current;
  };
  useEffect(() => { if (eager && canShareFiles) void prepare(); }, [paymentId]);

  const openChat = () => {
    const tab = window.open("", "_blank"); // opened during the click so it is not blocked
    action.run(async () => {
      try {
        const { url, filename, copied } = await api.post(`/whatsapp/bill/${paymentId}`);
        if (!copied) await api.download(`/payments/${paymentId}/receipt.pdf`, filename);
        if (tab) { tab.opener = null; tab.location.href = url; } else window.location.href = url;
        setHint(copied ? "Bill copied. In the chat press ⌘V to attach it, then Enter."
          : `Attach ${filename} from Downloads in the chat, then press send.`);
      } catch (e) {
        tab?.close();
        throw e;
      }
    });
  };

  const share = () => action.run(async () => {
    const bill = await prepare();
    try {
      await navigator.share({ files: [bill.file], text: bill.text });
    } catch (e) {
      const name = (e as Error).name;
      if (name === "AbortError") return; // menu closed without sending
      if (name === "NotAllowedError") return setHint("Bill is ready. Click Send bill once more.");
      throw e;
    }
    await api.post(`/whatsapp/bill/${paymentId}`); // record it in the message history
    setShared(true);
    setHint("PDF attached. Pick the member's chat in WhatsApp and press send.");
  });

  return (
    <>
      <button type="button" className={className} disabled={action.busy}
        onPointerEnter={() => { if (canShareFiles) void prepare(); }}
        onClick={canShareFiles ? share : openChat}><MessageCircle size={15} /> Send bill</button>
      {canShareFiles && !shared && (
        <button type="button" className="text-xs text-zinc-400 underline" disabled={action.busy} onClick={openChat}>
          Open chat instead
        </button>
      )}
      {hint && <span className="w-full text-xs text-amber-300">{hint}</span>}
      {action.error && <span className="w-full text-xs text-red-400">{action.error}</span>}
    </>
  );
}
