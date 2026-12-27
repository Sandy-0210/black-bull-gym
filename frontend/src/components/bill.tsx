import { MessageCircle } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { useAction } from "./ui";

/** Copies (or downloads) the bill PDF and opens the member's chat; staff attach it and press send. */
export function BillButton({ paymentId, className = "btn-ghost" }: { paymentId: string; className?: string }) {
  const action = useAction();
  const [hint, setHint] = useState("");
  return (
    <>
      <button type="button" className={className} disabled={action.busy} onClick={() => {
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
      }}><MessageCircle size={15} /> Send bill</button>
      {hint && <span className="w-full text-xs text-amber-300">{hint}</span>}
      {action.error && <span className="w-full text-xs text-red-400">{action.error}</span>}
    </>
  );
}
