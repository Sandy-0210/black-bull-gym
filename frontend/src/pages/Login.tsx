import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Alert, Field, useAction } from "../components/ui";
import { api, supabase } from "../lib/api";

const schema = z.object({ email: z.email("Enter your email"), password: z.string().min(1, "Enter your password") });

function Setup({ onSignedIn }: { onSignedIn: () => void }) {
  const [f, setF] = useState({ gym_name: "BLACK BULL", full_name: "", email: "", password: "" });
  const action = useAction();
  const field = (k: keyof typeof f, label: string, type = "text") => (
    <Field label={label}><input required type={type} minLength={k === "password" ? 10 : 1} autoComplete={k === "password" ? "new-password" : "on"} className="input" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>
  );
  return (
    <div className="flex min-h-screen items-center justify-center bg-[radial-gradient(ellipse_at_top,#3b0a0a,transparent_60%)] p-4">
      <form className="card w-full max-w-sm space-y-4" onSubmit={(e) => {
        e.preventDefault();
        action.run(async () => { await api.post("/auth/setup", f); await api.signIn(f.email, f.password); onSignedIn(); });
      }}>
        <div className="text-center">
          <img src="/logo.jpg" alt="Black Bull Fitness Studio" className="mx-auto h-28 w-28 rounded-2xl" />
          <h1 className="mt-3 text-xl font-black">Set up your gym</h1>
          <p className="text-sm text-zinc-400">One time only. This creates your owner account.</p>
        </div>
        {field("gym_name", "Gym name")}{field("full_name", "Your name")}{field("email", "Email", "email")}{field("password", "Password (10+ characters)", "password")}
        {action.error && <Alert>{action.error}</Alert>}
        <button className="btn w-full" disabled={action.busy}>Create and sign in</button>
      </form>
    </div>
  );
}

export default function Login({ onSignedIn, notice }: { onSignedIn: () => void; notice: string }) {
  const { register, handleSubmit, getValues, formState: { errors } } = useForm({ resolver: zodResolver(schema), defaultValues: { email: "", password: "" } });
  const { error, busy, run } = useAction();
  const [sent, setSent] = useState("");
  const [setup, setSetup] = useState(false);
  useEffect(() => { api.get("/auth/config").then((c) => setSetup(c.needs_setup), () => {}); }, []);
  if (setup) return <Setup onSignedIn={onSignedIn} />;
  return (
    <div className="flex min-h-screen items-center justify-center bg-[radial-gradient(ellipse_at_top,#3b0a0a,transparent_60%)] p-4">
      <form className="card w-full max-w-sm space-y-4" onSubmit={handleSubmit((v) => run(async () => { await api.signIn(v.email, v.password); onSignedIn(); }))}>
        <div className="text-center">
          <img src="/logo.jpg" alt="Black Bull Fitness Studio" className="mx-auto h-28 w-28 rounded-2xl" />
          <h1 className="mt-3 text-2xl font-black tracking-[.25em]">BLACK BULL</h1>
          <p className="text-sm text-zinc-400">Gym management</p>
        </div>
        <Field label="Email" error={errors.email?.message}><input type="email" autoComplete="username" className="input" {...register("email")} /></Field>
        <Field label="Password" error={errors.password?.message}><input type="password" autoComplete="current-password" className="input" {...register("password")} /></Field>
        {(error || notice) && <Alert>{error || notice}</Alert>}
        {sent && <Alert tone="info">{sent}</Alert>}
        <button className="btn w-full" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        {supabase ? (
          <button type="button" className="w-full cursor-pointer text-sm text-zinc-400 hover:text-white" onClick={() => run(async () => {
            const email = getValues("email");
            if (!email) throw new Error("Enter your email first");
            const { error } = await supabase!.auth.resetPasswordForEmail(email, { redirectTo: window.location.origin + "/settings" });
            if (error) throw error;
            setSent("If that account exists, a reset link is on its way.");
          })}>Forgot password?</button>
        ) : <p className="text-center text-xs text-zinc-500">Forgot your password? Ask the gym owner.</p>}
      </form>
    </div>
  );
}
