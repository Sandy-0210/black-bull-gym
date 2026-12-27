import { BarChart3, Bot, CalendarCheck, ClipboardList, CreditCard, UserCog, Dumbbell, LayoutDashboard, LogOut, Menu, MessageCircle, RefreshCw, Settings as Cog, Shield, Tags, Users } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { Alert } from "./components/ui";
import { api } from "./lib/api";
import Assistant from "./pages/Assistant";
import Attendance from "./pages/Attendance";
import Portal from "./pages/Portal";
import Trainers from "./pages/Trainers";
import Workouts from "./pages/Workouts";
import Dashboard from "./pages/Dashboard";
import Login from "./pages/Login";
import MemberProfile from "./pages/MemberProfile";
import Members from "./pages/Members";
import Payments from "./pages/Payments";
import Plans from "./pages/Plans";
import Platform from "./pages/Platform";
import Reminders from "./pages/Reminders";
import Reports from "./pages/Reports";
import Settings from "./pages/Settings";
import Subscriptions from "./pages/Subscriptions";

export type Me = { email: string; full_name: string; roles: string[]; business: { name: string } | null; whatsapp_dry_run: boolean };
const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext)!;

const NAV = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard },
  { to: "/members", label: "Members", icon: Users },
  { to: "/plans", label: "Membership Plans", icon: Tags },
  { to: "/subscriptions", label: "Subscriptions", icon: Dumbbell },
  { to: "/renewals", label: "Renewals", icon: RefreshCw },
  { to: "/reminders", label: "WhatsApp Reminders", icon: MessageCircle },
  { to: "/payments", label: "Payments", icon: CreditCard },
  { to: "/attendance", label: "Attendance", icon: CalendarCheck },
  { to: "/trainers", label: "Trainers", icon: UserCog },
  { to: "/workouts", label: "Workout Plans", icon: ClipboardList, owner: true },
  { to: "/reports", label: "Reports", icon: BarChart3, owner: true },
  { to: "/assistant", label: "AI Assistant", icon: Bot },
  { to: "/settings", label: "Settings", icon: Cog },
];

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      setError("");
      setMe((await api.hasSession()) ? await api.get<Me>("/auth/me") : null);
    } catch (e) {
      setMe(null);
      setError((e as Error).message);
    } finally {
      setReady(true);
    }
  }, []);
  const signOut = useCallback(async () => { await api.signOut(); setMe(null); }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    window.addEventListener("bb:signout", signOut);
    return () => window.removeEventListener("bb:signout", signOut);
  }, [signOut]);

  if (!ready) return null;
  if (!me) return <Login onSignedIn={load} notice={error} />;

  const isOwner = me.roles.includes("OWNER");
  const isStaff = isOwner || me.roles.includes("RECEPTIONIST");
  const isSuper = me.roles.includes("SUPER_ADMIN");
  const isTrainer = me.roles.includes("TRAINER");
  const nav = isStaff ? NAV.filter((n) => isOwner || !n.owner)
    : isTrainer ? [{ to: "/workouts", label: "Workout Plans", icon: ClipboardList }, { to: "/trainers", label: "Schedule", icon: CalendarCheck }, { to: "/settings", label: "Settings", icon: Cog }]
    : me.roles.includes("MEMBER") ? [{ to: "/", label: "My membership", icon: Dumbbell }, { to: "/settings", label: "Settings", icon: Cog }]
    : [];

  return (
    <MeContext.Provider value={me}>
      <div className="min-h-screen lg:flex">
        <aside className="border-b border-line bg-panel lg:sticky lg:top-0 lg:h-screen lg:w-60 lg:shrink-0 lg:border-r lg:border-b-0">
          <div className="flex items-center justify-between p-4">
            <div className="flex items-center gap-3">
              <img src="/bull.svg" alt="" className="h-9 w-9" />
              <div>
                <div className="font-black uppercase tracking-widest">{me.business?.name ?? "Platform"}</div>
                <div className="text-xs text-zinc-500">{me.full_name}</div>
              </div>
            </div>
            <button className="btn-ghost lg:hidden" aria-label="Menu" onClick={() => setOpen(!open)}><Menu size={18} /></button>
          </div>
          <nav className={`${open ? "block" : "hidden"} space-y-1 px-3 pb-4 lg:block`}>
            {[...nav, ...(isSuper ? [{ to: "/platform", label: "Super Admin", icon: Shield }] : [])].map(({ to, label, icon: Icon }) => (
              <NavLink key={to} to={to} end={to === "/"} onClick={() => setOpen(false)}
                className={({ isActive }) => `flex items-center gap-3 rounded-lg px-3 py-2 text-sm ${isActive ? "bg-bull font-semibold text-white" : "text-zinc-400 hover:bg-white/5 hover:text-white"}`}>
                <Icon size={17} /> {label}
              </NavLink>
            ))}
            <button onClick={signOut} className="flex w-full cursor-pointer items-center gap-3 rounded-lg px-3 py-2 text-sm text-zinc-400 hover:text-white">
              <LogOut size={17} /> Sign out
            </button>
          </nav>
        </aside>
        <main className="min-w-0 flex-1 space-y-4 p-4 lg:p-8">
          {me.whatsapp_dry_run && isStaff && <Alert tone="info">WhatsApp is in test mode: messages are marked “Simulated” and nothing is sent to members.</Alert>}
          {isStaff ? (
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/members" element={<Members />} />
              <Route path="/members/:id" element={<MemberProfile />} />
              <Route path="/plans" element={<Plans />} />
              <Route path="/subscriptions" element={<Subscriptions key="all" />} />
              <Route path="/renewals" element={<Subscriptions key="renewals" renewals />} />
              <Route path="/reminders" element={<Reminders />} />
              <Route path="/payments" element={<Payments />} />
              <Route path="/attendance" element={<Attendance />} />
              {isOwner && <Route path="/reports" element={<Reports />} />}
              {isOwner && <Route path="/workouts" element={<Workouts />} />}
              <Route path="/trainers" element={<Trainers />} />
              <Route path="/assistant" element={<Assistant />} />
              <Route path="/settings" element={<Settings />} />
              {isSuper && <Route path="/platform" element={<Platform />} />}
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          ) : isSuper ? (
            <Routes>
              <Route path="/platform" element={<Platform />} />
              <Route path="*" element={<Navigate to="/platform" replace />} />
            </Routes>
          ) : isTrainer ? (
            <Routes>
              <Route path="/workouts" element={<Workouts />} />
              <Route path="/trainers" element={<Trainers />} />
              <Route path="/settings" element={<Settings />} />
              <Route path="*" element={<Navigate to="/workouts" replace />} />
            </Routes>
          ) : (
            <Routes>
              <Route path="/" element={<Portal />} />
              <Route path="/settings" element={<Settings />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          )}
        </main>
      </div>
    </MeContext.Provider>
  );
}
