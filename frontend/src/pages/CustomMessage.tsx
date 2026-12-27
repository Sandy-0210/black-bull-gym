import { useState } from "react";
import { Alert, Field, useAction } from "../components/ui";
import { api } from "../lib/api";

const EMOJIS = ["💪", "🔥", "🏋️", "🎉", "👋", "⭐", "📢", "✅", "🗓️", "🙏"];

/** WhatsApp accepts a pasted image, and browsers can only put PNG on the clipboard. */
async function toPng(file: File): Promise<Blob> {
  const image = await createImageBitmap(file);
  const scale = Math.min(1, 1600 / Math.max(image.width, image.height));
  const canvas = Object.assign(document.createElement("canvas"), { width: image.width * scale, height: image.height * scale });
  canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((done, fail) => canvas.toBlob((b) => (b ? done(b) : fail(new Error("Could not read that photo"))), "image/png"));
}

export default function CustomMessage() {
  const [text, setText] = useState("");
  const [audience, setAudience] = useState("ANNOUNCEMENT");
  const [photo, setPhoto] = useState<{ blob: Blob; url: string; name: string } | null>(null);
  const [list, setList] = useState<any[] | null>(null);
  const [sent, setSent] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const action = useAction();

  const copyPhoto = () => navigator.clipboard.write([new ClipboardItem({ "image/png": photo!.blob })]);
  const send = (r: any) => action.run(async () => {
    if (photo) await copyPhoto(); // before the chat opens: copying needs this page in front
    window.open(r.url, "_blank", "noopener");
    await api.post(`/whatsapp/messages/${r.id}/open`);
    setSent((s) => [...s, r.id]);
    setNote(photo ? "Photo copied. In the chat press ⌘V, then Enter. Press Enter again if the text is still waiting." : "Press send in WhatsApp.");
  });

  return (
    <div className="space-y-4">
      <form className="card space-y-3" onSubmit={(e) => {
        e.preventDefault();
        action.run(async () => {
          const { recipients } = await api.post("/whatsapp/custom", { text, audience });
          setList(recipients);
          setSent([]);
          setNote("");
        });
      }}>
        <Field label="Message ({name} becomes the member's name)">
          <textarea required maxLength={900} rows={5} className="input" value={text} onChange={(e) => { setText(e.target.value); setList(null); }} />
        </Field>
        <div className="flex flex-wrap gap-1">
          {EMOJIS.map((x) => <button key={x} type="button" className="btn-ghost" onClick={() => { setText(text + x); setList(null); }}>{x}</button>)}
          <span className="self-center text-xs text-zinc-500">More: ⌃⌘Space</span>
        </div>
        <Field label="Photo (optional)">
          <input type="file" accept="image/jpeg,image/png,image/webp" className="input" onChange={(e) => {
            const file = e.target.files?.[0];
            if (!file) return setPhoto(null);
            action.run(async () => { const blob = await toPng(file); setPhoto({ blob, url: URL.createObjectURL(blob), name: file.name }); });
          }} />
        </Field>
        {photo && <img src={photo.url} alt={photo.name} className="max-h-48 rounded-lg" />}
        <Field label="Send to">
          <select className="input" value={audience} onChange={(e) => { setAudience(e.target.value); setList(null); }}>
            <option value="ANNOUNCEMENT">All members who agreed to WhatsApp (gym news, holidays, timings)</option>
            <option value="OFFER">Only members who also agreed to offers (discounts, promotions)</option>
          </select>
        </Field>
        <button className="btn w-full" disabled={action.busy || !text.trim()}>Prepare send list</button>
      </form>
      {action.error && <Alert>{action.error}</Alert>}
      {list && (
        <div className="card space-y-3">
          <h2 className="font-semibold">{sent.length} of {list.length} opened</h2>
          {note && <Alert tone="info">{note}</Alert>}
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-ghost" onClick={() => action.run(async () => { await navigator.clipboard.writeText(text.replaceAll("{name}", "there")); setNote("Text copied for a WhatsApp broadcast list."); })}>Copy text</button>
            {photo && <button type="button" className="btn-ghost" onClick={() => action.run(async () => { await copyPhoto(); setNote("Photo copied."); })}>Copy photo</button>}
          </div>
          {list.map((r) => (
            <div key={r.id} className="flex items-center justify-between gap-2 border-t border-line pt-2 text-sm">
              <span>{r.name}</span>
              <button type="button" className={sent.includes(r.id) ? "btn-ghost" : "btn"} disabled={sent.includes(r.id) || action.busy} onClick={() => send(r)}>
                {sent.includes(r.id) ? "Opened" : "Send"}
              </button>
            </div>
          ))}
          {!list.length && <p className="text-sm text-zinc-500">No member has agreed to receive this yet. Tick the consent box on their profile after they agree.</p>}
        </div>
      )}
    </div>
  );
}
