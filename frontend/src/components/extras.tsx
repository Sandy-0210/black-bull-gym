import QRCode from "qrcode";
import { MessageCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { api, supabase } from "../lib/api";
import { Alert, Field, Modal, useAction } from "./ui";

export function QrImage({ code, name }: { code: string; name: string }) {
  const [url, setUrl] = useState("");
  useEffect(() => { QRCode.toDataURL(code, { width: 512, margin: 2 }).then(setUrl); }, [code]);
  if (!url) return null;
  return (
    <div className="space-y-3 text-center">
      <img src={url} alt={`Check-in QR code for ${name}`} className="mx-auto w-56 rounded-lg" />
      <a className="btn-ghost" href={url} download={`qr-${name}.png`}>Download QR</a>
    </div>
  );
}

/** Opens WhatsApp with the message filled in; the staff member presses send. Needs no Meta setup. */
export function WhatsAppButton({ memberId, template, onDone, label = "WhatsApp" }: { memberId: string; template: string; onDone?: () => void; label?: string }) {
  const action = useAction();
  return (
    <>
      <button className="btn-ghost" disabled={action.busy} onClick={() => {
        const tab = window.open("", "_blank"); // opened during the click so it is not blocked
        action.run(async () => {
          try {
            const { url } = await api.post("/whatsapp/link", { member_id: memberId, template_key: template });
            if (tab) { tab.opener = null; tab.location.href = url; } else window.location.href = url;
            onDone?.();
          } catch (e) {
            tab?.close();
            throw e;
          }
        });
      }}><MessageCircle size={15} /> {label}</button>
      {action.error && <span className="text-xs text-red-400">{action.error}</span>}
    </>
  );
}

export function LoginDialog({ path, name, onClose, onDone }: { path: string; name: string; onClose: () => void; onDone: () => void }) {
  const [email, setEmail] = useState("");
  const [secret, setSecret] = useState("");
  const action = useAction();
  return (
    <Modal title={`Login for ${name}`} onClose={onClose}>
      <form className="space-y-3" onSubmit={(e) => {
        e.preventDefault();
        action.run(async () => { await api.post(path, { email, [supabase ? "supabase_user_id" : "password"]: secret }); onDone(); onClose(); });
      }}>
        <Field label="Email"><input type="email" required className="input" value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
        <Field label={supabase ? "Supabase user ID" : "Temporary password (10+)"}>
          <input required minLength={10} type={supabase ? "text" : "password"} autoComplete="new-password" className="input" value={secret} onChange={(e) => setSecret(e.target.value)} />
        </Field>
        {action.error && <Alert>{action.error}</Alert>}
        <button className="btn w-full" disabled={action.busy}>Create login</button>
      </form>
    </Modal>
  );
}
