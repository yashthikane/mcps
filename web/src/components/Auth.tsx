import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api, SIGNED_OUT, type Me } from "../api";
import { DonnaOrb, Icon } from "../icons";
import { Dialog, DialogHead, useToast } from "./ui";

const MIN_PASSWORD = 10;
const inviteCode = () => new URLSearchParams(window.location.search).get("invite") || "";

/** Decides what the browser shows: the app, the sign-in page, or "choose your password" from a one-time link.
 *  `me` is null when no sign-in is set up at all (Donna on one computer): the app then runs as the super admin. */
export default function AuthGate({ children }: { children: (me: Me | null, signOut: () => void) => ReactNode }) {
  const [state, setState] = useState<{ enabled: boolean; me: Me | null } | null>(null);
  const [down, setDown] = useState(false);
  const [code, setCode] = useState(inviteCode);

  const load = useCallback(async () => {
    try { setState(await api.authState()); setDown(false); } catch { setDown(true); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {   // any call answered "sign in to continue": the session ended
    const out = () => setState((s) => (s && s.enabled ? { enabled: true, me: null } : s));
    window.addEventListener(SIGNED_OUT, out);
    return () => window.removeEventListener(SIGNED_OUT, out);
  }, []);
  const signedIn = (me: Me | null) => {
    if (code) { window.history.replaceState(null, "", window.location.pathname); setCode(""); }
    setState({ enabled: true, me });
  };
  const signOut = async () => {
    try { await api.logout(); } catch { /* signed out here either way */ }
    setState({ enabled: true, me: null });
  };

  if (down) return <AuthShell><p className="au-sub">Donna's server isn't answering.</p><button className="btn btn-secondary au-go" onClick={load}>Try again</button></AuthShell>;
  if (!state) return <AuthShell><p className="au-sub">Loading…</p></AuthShell>;
  if (code) return <ChoosePassword code={code} onDone={signedIn} onLeave={() => signedIn(state.me)} />;
  if (state.enabled && !state.me) return <SignIn onDone={signedIn} />;
  return <>{children(state.me, signOut)}</>;
}

function AuthShell({ children }: { children: ReactNode }) {
  return (
    <main className="au">
      <section className="au-card">
        <div className="au-brand"><DonnaOrb size={44} /><b>Donna</b></div>
        {children}
      </section>
    </main>
  );
}

function SignIn({ onDone }: { onDone: (me: Me | null) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError("");
    try { onDone((await api.login(email.trim(), password)).me); } catch (err) { setError((err as Error).message); setPassword(""); } finally { setBusy(false); }
  };
  return (
    <AuthShell>
      <h1 className="au-title">Sign in</h1>
      <p className="au-sub">Your team's AI agent. Use the email your admin invited you with.</p>
      <form className="au-form" onSubmit={submit}>
        <div className="field"><label htmlFor="au-email">Email</label>
          <input className="input" id="au-email" type="email" autoComplete="username" autoFocus required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
        <div className="field"><label htmlFor="au-pass">Password</label>
          <input className="input" id="au-pass" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
        {error && <p className="au-err" role="alert">{error}</p>}
        <button className="btn btn-primary au-go" type="submit" disabled={busy || !email.trim() || !password}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
      <p className="au-foot">Forgot your password? Ask your admin for a new sign-in link.</p>
    </AuthShell>
  );
}

/** Two password boxes that must match; reports the password once it is long enough and the same in both. */
function NewPassword({ id, onValid }: { id: string; onValid: (password: string) => void }) {
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  useEffect(() => { onValid(a.length >= MIN_PASSWORD && a === b ? a : ""); }, [a, b, onValid]);
  const hint = !a ? `At least ${MIN_PASSWORD} characters. A few words you'll remember work well.`
    : a.length < MIN_PASSWORD ? `${MIN_PASSWORD - a.length} more character${MIN_PASSWORD - a.length === 1 ? "" : "s"}.` : b && a !== b ? "The two don't match yet." : "Looks good.";
  return (<>
    <div className="field"><label htmlFor={`${id}-a`}>New password</label>
      <input className="input" id={`${id}-a`} type="password" autoComplete="new-password" value={a} onChange={(e) => setA(e.target.value)} /></div>
    <div className="field"><label htmlFor={`${id}-b`}>Type it again</label>
      <input className="input" id={`${id}-b`} type="password" autoComplete="new-password" value={b} onChange={(e) => setB(e.target.value)} />
      <span className="help">{hint}</span></div>
  </>);
}

function ChoosePassword({ code, onDone, onLeave }: { code: string; onDone: (me: Me | null) => void; onLeave: () => void }) {
  const [who, setWho] = useState<{ name: string; email: string; new: boolean } | null>(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [gone, setGone] = useState("");
  useEffect(() => { api.loginLink(code).then(setWho).catch((e) => setGone((e as Error).message)); }, [code]);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError("");
    try { onDone((await api.acceptLink(code, password)).me); } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };
  if (gone) return <AuthShell><h1 className="au-title">This link doesn't work any more</h1><p className="au-sub">{gone}</p>
    <button className="btn btn-secondary au-go" onClick={onLeave}>Go to sign in</button></AuthShell>;
  if (!who) return <AuthShell><p className="au-sub">Checking your link…</p></AuthShell>;
  const first = who.name.split(" ")[0];
  return (
    <AuthShell>
      <h1 className="au-title">{who.new ? `Welcome${first ? `, ${first}` : ""}` : "Choose a new password"}</h1>
      <p className="au-sub">{who.new ? "You've been invited to your team's Donna. Choose a password to finish." : "Everything signed in with the old one is signed out."}</p>
      <form className="au-form" onSubmit={submit}>
        <div className="field"><label htmlFor="au-who">You sign in as</label><input className="input" id="au-who" value={who.email} readOnly autoComplete="username" /></div>
        <NewPassword id="au-new" onValid={setPassword} />
        {error && <p className="au-err" role="alert">{error}</p>}
        <button className="btn btn-primary au-go" type="submit" disabled={busy || !password}>{busy ? "Saving…" : who.new ? "Create my sign-in" : "Save and sign in"}</button>
      </form>
    </AuthShell>
  );
}

/** The signed-in person at the bottom of the sidebar: who they are, their role, change password, sign out. */
export function AccountCard({ me, onSignOut }: { me: Me; onSignOut: () => void }) {
  const [menu, setMenu] = useState(false);
  const [password, setPassword] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!menu) return;
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setMenu(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [menu]);
  return (
    <div className="acct" ref={box}>
      <button className="acct-btn" onClick={() => setMenu(!menu)} aria-expanded={menu} aria-label={`${me.name || me.email}, ${me.role_label}. Account menu`}>
        <span className="acct-av" aria-hidden>{(me.name || me.email).slice(0, 1).toUpperCase()}</span>
        <span className="acct-t"><b>{me.name || me.email}</b><small>{me.role_label}</small></span>
        <Icon name="chevdown" size={14} />
      </button>
      {menu && (
        <div className="acct-menu" role="menu">
          <div className="acct-mail">{me.email}</div>
          <button role="menuitem" onClick={() => { setMenu(false); setPassword(true); }}><Icon name="key" size={15} />Change password</button>
          <button role="menuitem" onClick={onSignOut}><Icon name="x" size={15} />Sign out</button>
        </div>
      )}
      {password && <PasswordDialog onClose={() => setPassword(false)} />}
    </div>
  );
}

function PasswordDialog({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = async () => {
    setBusy(true); setError("");
    try { await api.changePassword(current, next); toast("Password changed. Your other devices are signed out."); onClose(); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Dialog open onClose={onClose} labelledBy="pw-title">
      <div className="dlg">
        <DialogHead id="pw-title" eyebrow="■ Your account" title="Change password" onClose={onClose} />
        <div className="dlg-body">
          <div className="field"><label htmlFor="pw-cur">Current password</label>
            <input className="input" id="pw-cur" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} /></div>
          <NewPassword id="pw-new" onValid={setNext} />
          {error && <p className="au-err" role="alert">{error}</p>}
        </div>
        <div className="dlg-foot"><button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy || !current || !next} onClick={save}>{busy ? "Saving…" : "Change password"}</button></div>
      </div>
    </Dialog>
  );
}

/** The super admin switches the sign-in on by creating his own account (Team → Web app). */
export function OwnLoginDialog({ name: known, onClose, onDone }: { name: string; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState(known);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = async () => {
    setBusy(true); setError("");
    try { await api.setupLogin(email.trim(), name.trim(), password); onDone(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Dialog open onClose={onClose} labelledBy="ol-title">
      <div className="dlg">
        <DialogHead id="ol-title" eyebrow="■ Web app" title="Create your sign-in" onClose={onClose} />
        <div className="dlg-body">
          <p>From now on Donna's web app asks everyone to sign in. You are the super admin; teammates get in with a link from their profile, with the rights of their role.</p>
          <div className="two">
            <div className="field"><label htmlFor="ol-name">Your name</label>
              <input className="input" id="ol-name" autoComplete="name" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} /></div>
            <div className="field"><label htmlFor="ol-email">Your email</label>
              <input className="input" id="ol-email" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
          </div>
          <NewPassword id="ol-new" onValid={setPassword} />
          <p className="help">Forgot it later? On the server, <span className="mono">python -m donna login-reset</span> prints a one-time link.</p>
          {error && <p className="au-err" role="alert">{error}</p>}
        </div>
        <div className="dlg-foot"><button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy || !name.trim() || !email.trim() || !password} onClick={save}>{busy ? "Saving…" : "Turn on sign-in"}</button></div>
      </div>
    </Dialog>
  );
}
