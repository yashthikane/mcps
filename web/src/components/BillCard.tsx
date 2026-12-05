import { useEffect, useMemo, useState } from "react";
import { api, type ExpenseDraft, type PakkaBalances, type ToolEvent } from "../api";
import { Icon } from "../icons";

/* Bills and payments for Pakka (approved mockup docs/design/donna-expense-ui-mockup.html).
   add_shared_expense / settle_up only make a draft (B12); this card shows it, lets the owner fix it, and saves it
   with the Save button. expense_balances gets a balance card. Nothing here talks to Pakka directly: the
   /expense-drafts and /pakka routes do, through its Splitwise-style API. */

const DRAFT_TOOLS = new Set(["add_shared_expense", "settle_up"]);
const DRAFT_ID = /\bDraft (B\d{1,7})\b/;
type Mode = "equal" | "exact" | "percent" | "shares";
const MODES: [Mode, string][] = [["equal", "Equally"], ["exact", "₹"], ["percent", "%"], ["shares", "Shares"]];
const COLOURS = ["#7c3aed", "#0ea5e9", "#db2777", "#16a34a", "#f59e0b", "#14b8a6", "#e11d48", "#6366f1"];

export const rs = (paise: number) =>
  "₹" + (paise / 100).toLocaleString("en-IN", { minimumFractionDigits: paise % 100 ? 2 : 0, maximumFractionDigits: 2 });

function colour(id: string) {
  let h = 0;
  for (const c of id) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return id === "me" ? COLOURS[0] : COLOURS[1 + (h % (COLOURS.length - 1))];
}

function Avatar({ id, name, size = 20 }: { id: string; name: string; size?: number }) {
  return <span className="bc-av" style={{ background: colour(id), width: size, height: size, fontSize: size * 0.48 }} aria-hidden="true">{(name || "?")[0].toUpperCase()}</span>;
}

function equal(total: number, n: number) {
  const b = Math.floor(total / n), x = total - b * n;
  return Array.from({ length: n }, (_, i) => b + (i < x ? 1 : 0));
}

function byWeights(total: number, w: number[]) {  // largest remainder, so it adds up to the paisa
  const sum = w.reduce((a, b) => a + b, 0);
  if (!sum) return w.map(() => 0);
  const raw = w.map((x) => (total * x) / sum), fl = raw.map(Math.floor);
  const left = total - fl.reduce((a, b) => a + b, 0);
  raw.map((r, i) => [r - fl[i], i]).sort((a, b) => b[0] - a[0]).slice(0, left).forEach(([, i]) => fl[i]++);
  return fl;
}

function toPaise(text: string) {
  const v = parseFloat(String(text).replace(/[₹,\s]/g, ""));
  return Number.isFinite(v) && v > 0 ? Math.round(v * 100) : 0;
}

/** Bill cards for every draft made in this turn (found by the id in the tool result). */
export function Bills({ tools }: { tools: ToolEvent[] }) {
  const ids = tools.filter((t) => DRAFT_TOOLS.has(t.name) && t.status === "done").map((t) => t.preview.match(DRAFT_ID)?.[1]).filter(Boolean) as string[];
  const hasBalance = tools.some((t) => t.name === "expense_balances" && t.status === "done" && !t.preview.startsWith("Error"));
  if (!ids.length && !hasBalance) return null;
  return (
    <div className="bills">
      {hasBalance && <BalanceCard />}
      {ids.map((id) => <BillCard key={id} id={id} />)}
    </div>
  );
}

export function BillCard({ id }: { id: string }) {
  const [d, setD] = useState<ExpenseDraft | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.expenseDraft(id).then(setD).catch((e) => setErr((e as Error).message)); }, [id]);

  const act = async (fn: () => Promise<ExpenseDraft>) => {
    setBusy(true); setErr("");
    try { setD(await fn()); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };

  if (!d) return err ? <p className="bc-note err">{err}</p> : <div className="bill-card skeleton" aria-busy="true" />;
  if (d.status === "saved" || d.status === "saving") return <Receipt d={d} busy={busy} err={err} onUndo={() => act(() => api.undoDraft(d.id))} />;
  if (d.status !== "draft") {
    const why = { cancelled: "Cancelled · nothing was saved.", superseded: "Replaced by a newer version below.", expired: "This draft expired (30 min); ask Donna again.",
      undone: `Undone · ${d.description} ${rs(d.cost)} was removed from Pakka.`, waiting: "Waiting for your approval in Inbox → Approvals." }[d.status as string] ?? d.status;
    return <p className="bc-note">{d.id} · {why}</p>;
  }
  if (d.contact_id) return <p className="bc-note">{d.id} · {d.description} {rs(d.cost)}: they confirm it in their chat.</p>;
  return d.kind === "payment"
    ? <PaymentEditor d={d} busy={busy} err={err} onSave={(e) => act(() => api.saveDraft(d.id, e))} onCancel={() => act(() => api.cancelDraft(d.id))} />
    : <BillEditor d={d} busy={busy} err={err} onSave={(e) => act(() => api.saveDraft(d.id, e))} onCancel={() => act(() => api.cancelDraft(d.id))} />;
}

type EditorProps = { d: ExpenseDraft; busy: boolean; err: string; onSave: (edits: Parameters<typeof api.saveDraft>[1]) => void; onCancel: () => void };

function BillEditor({ d, busy, err, onSave, onCancel }: EditorProps) {
  const names = useMemo(() => Object.fromEntries([...d.people, ...d.users].map((p) => [p.id, p.name])), [d]);
  const name = (pid: string) => (pid === d.who ? "You" : names[pid] ?? "Someone");
  const everyone = useMemo(() => [...new Set([...d.people.map((p) => p.id), ...d.users.map((u) => u.id)])], [d]);
  const payers0 = d.users.filter((u) => u.paid);
  const [desc, setDesc] = useState(d.description);
  const [amount, setAmount] = useState(String(d.cost / 100));
  const [date, setDate] = useState(d.date);
  const [payer, setPayer] = useState<string>(payers0.length === 1 ? payers0[0].id : "");  // "" = several payers, kept as they were
  const [people, setPeople] = useState<string[]>(everyone.filter((p) => d.users.some((u) => u.id === p && u.owed)));
  const [mode, setMode] = useState<Mode>(d.mode === "exact" ? "exact" : "equal");
  const [vals, setVals] = useState<Record<string, string>>(() => Object.fromEntries(d.users.map((u) => [u.id, d.mode === "exact" ? (u.owed / 100).toFixed(2) : ""])));
  const total = toPaise(amount);

  const owed = useMemo(() => {
    const t = total, ids = people;
    if (!ids.length) return {} as Record<string, number>;
    if (mode === "equal") { const parts = equal(t, ids.length); return Object.fromEntries(ids.map((p, i) => [p, parts[i]])); }
    const v = ids.map((p) => parseFloat(vals[p] ?? "") || 0);
    if (mode === "exact") return Object.fromEntries(ids.map((p, i) => [p, Math.round(v[i] * 100)]));
    const parts = byWeights(t, v);
    return Object.fromEntries(ids.map((p, i) => [p, parts[i]]));
  }, [total, people, mode, vals]);

  const paid: Record<string, number> = payer ? { [payer]: total } : Object.fromEntries(payers0.map((u) => [u.id, u.paid]));
  const owedSum = Object.values(owed).reduce((a, b) => a + b, 0);
  const pctSum = people.reduce((a, p) => a + (parseFloat(vals[p] ?? "") || 0), 0);
  const problem = people.length + (payer && !people.includes(payer) ? 1 : 0) < 2 ? "Pick at least two people"
    : !total ? "Enter the amount"
    : !payer && total !== d.cost ? "Several people paid: change the amount by asking Donna"
    : mode === "percent" && Math.abs(pctSum - 100) > 1e-9 ? `${+pctSum.toFixed(2)}% of 100%`
    : mode === "shares" && !owedSum ? "Give each person some shares"
    : owedSum !== total ? `${rs(owedSum)} of ${rs(total)} · ${rs(Math.abs(total - owedSum))} ${owedSum < total ? "left" : "too much"}`
    : "";

  const effect: string[] = [];
  if (!problem && payer) {
    for (const p of people) if (p !== payer && owed[p]) effect.push(`${name(p)} ${p === d.who ? "owe" : "owes"} ${payer === d.who ? "you" : name(payer)} ${rs(owed[p])}`);
    if (owed[d.who]) effect.push(`your spending +${rs(owed[d.who])}`);
  }

  const switchMode = (m: Mode) => {
    const parts = equal(total, Math.max(1, people.length));
    const next: Record<string, string> = {};
    people.forEach((p, i) => { next[p] = m === "exact" ? (parts[i] / 100).toFixed(2) : m === "percent" ? String(+(100 / people.length).toFixed(2)) : m === "shares" ? "1" : ""; });
    if (m === "percent" && people.length === 3) { next[people[0]] = "33.34"; next[people[1]] = "33.33"; next[people[2]] = "33.33"; }
    setVals(next); setMode(m);
  };
  const toggle = (pid: string) => setPeople(people.includes(pid) ? people.filter((x) => x !== pid) : everyone.filter((x) => people.includes(x) || x === pid));
  const save = () => onSave({ description: desc, date, cost: total, paid, owed: Object.fromEntries(Object.entries(owed).filter(([, v]) => v)), mode });

  return (
    <div className="bill-card" aria-label={`Bill ${d.id}, not saved yet`}>
      <div className="bc-head">
        <span className="bc-ic"><Icon name="wallet" size={18} /></span>
        <div className="bc-title">
          <input value={desc} onChange={(e) => setDesc(e.target.value)} aria-label="Description" maxLength={120} />
          <div className="bc-sub">
            {d.group && <span className="bc-pill"><Icon name="users" size={12} />{d.group.name}</span>}
            {d.category && <span className="bc-pill">{d.category}</span>}
            <label className="bc-pill bc-date"><input type="date" value={date} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setDate(e.target.value)} aria-label="Date" /></label>
          </div>
        </div>
        <label className="bc-amt"><span>₹</span><input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-label="Amount in rupees" /></label>
      </div>

      <div className="bc-sec">
        <div className="bc-lbl">Paid by</div>
        {payer ? (
          <div className="bc-chips">
            {everyone.map((p) => (
              <button key={p} className={`bc-chip${payer === p ? " on" : ""}`} onClick={() => setPayer(p)}><Avatar id={p} name={name(p)} />{name(p)}</button>
            ))}
          </div>
        ) : <p className="bc-several">{payers0.map((u) => `${name(u.id)} ${rs(u.paid)}`).join(" · ")}</p>}
      </div>

      <div className="bc-sec">
        <div className="bc-lbl">
          <span>Split between</span>
          <span className="bc-seg" role="group" aria-label="How to split">
            {MODES.map(([m, label]) => <button key={m} className={mode === m ? "on" : ""} aria-pressed={mode === m} onClick={() => switchMode(m)}>{label}</button>)}
          </span>
        </div>
        <div className="bc-chips">
          {everyone.map((p) => (
            <button key={p} className={`bc-chip${people.includes(p) ? " on" : ""}`} aria-pressed={people.includes(p)} onClick={() => toggle(p)}><Avatar id={p} name={name(p)} />{name(p)}</button>
          ))}
        </div>
        {people.map((p) => (
          <div className="bc-row" key={p}>
            <Avatar id={p} name={name(p)} />
            <span className="bc-nm">{name(p)}{paid[p] ? <span className="bc-paid"> · paid {rs(paid[p])}</span> : null}</span>
            <span className="bc-calc">{mode === "equal" ? "" : rs(owed[p] ?? 0)}</span>
            <input value={mode === "equal" ? rs(owed[p] ?? 0) : vals[p] ?? ""} readOnly={mode === "equal"} aria-label={`${name(p)}'s share`}
              placeholder={mode === "percent" ? "%" : mode === "shares" ? "shares" : "₹"} onChange={(e) => setVals({ ...vals, [p]: e.target.value })} />
          </div>
        ))}
        <div className="bc-sum"><span>Total</span><span className={problem ? "bad" : "ok"}>{problem || `✓ ${rs(total)} · adds up`}</span></div>
      </div>

      {effect.length > 0 && <div className="bc-effect"><Icon name="check" size={15} /><span>{effect.join(" · ")}</span></div>}
      {err && <p className="bc-err" role="alert">{err}</p>}
      <div className="bc-foot">
        <span className="bc-hint">{d.id} · draft, not saved yet</span>
        <button className="btn btn-ghost btn-sm" onClick={onCancel} disabled={busy}>Cancel</button>
        <button className="btn btn-primary btn-sm" onClick={save} disabled={busy || !!problem}>{busy ? "Saving…" : "Save to Pakka"}</button>
      </div>
    </div>
  );
}

function PaymentEditor({ d, busy, err, onSave, onCancel }: EditorProps) {
  const from0 = d.users.find((u) => u.paid)!, to0 = d.users.find((u) => u.owed)!;
  const [from, setFrom] = useState(from0.id), [to, setTo] = useState(to0.id);
  const [amount, setAmount] = useState(String(d.cost / 100));
  const [date, setDate] = useState(d.date);
  const names = Object.fromEntries([...d.people, ...d.users].map((p) => [p.id, p.name]));
  const name = (pid: string) => (pid === d.who ? "You" : names[pid] ?? "Someone");
  const total = toPaise(amount);
  return (
    <div className="bill-card" aria-label={`Payment ${d.id}, not saved yet`}>
      <div className="bc-sec bc-first">
        <div className="bc-lbl"><span>Payment{d.group ? ` · ${d.group.name}` : ""}</span>
          <label className="bc-pill bc-date"><input type="date" value={date} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setDate(e.target.value)} aria-label="Date" /></label></div>
        <div className="bc-pair">
          <div className="bc-person"><Avatar id={from} name={name(from)} size={34} /><b>{name(from)}</b><small>pays</small></div>
          <button className="bc-swap" onClick={() => { setFrom(to); setTo(from); }} title="Swap who paid" aria-label="Swap who paid"><Icon name="refresh" size={15} /></button>
          <div className="bc-person"><Avatar id={to} name={name(to)} size={34} /><b>{name(to)}</b><small>receives</small></div>
        </div>
        <label className="bc-big"><span>₹</span><input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-label="Amount in rupees" /></label>
        <p className="bc-center">{total ? `${name(from)} paid ${to === d.who ? "you" : name(to)} ${rs(total)}` : "Enter the amount"}</p>
      </div>
      {err && <p className="bc-err" role="alert">{err}</p>}
      <div className="bc-foot">
        <span className="bc-hint">{d.id} · draft, not saved yet</span>
        <button className="btn btn-ghost btn-sm" onClick={onCancel} disabled={busy}>Cancel</button>
        <button className="btn btn-primary btn-sm" disabled={busy || !total} onClick={() => onSave({ date, cost: total, paid: { [from]: total }, owed: { [to]: total } })}>
          {busy ? "Saving…" : "Record payment"}</button>
      </div>
    </div>
  );
}

function Receipt({ d, busy, err, onUndo }: { d: ExpenseDraft; busy: boolean; err: string; onUndo: () => void }) {
  const name = (u: { id: string; name: string }) => (u.id === d.who ? "You" : u.name);
  return (
    <div className="bill-receipt">
      <div className="bc-rtop">
        <span className="bc-tick"><Icon name="check" size={15} /></span>
        <div>
          <b>{d.kind === "payment" ? d.effect[0] ?? "Payment" : d.description}</b>
          <span className="bc-muted"> · {rs(d.cost)}{d.group ? ` · ${d.group.name}` : ""} · {d.date}</span>
          <div className="bc-muted bc-small">Saved in Pakka{d.kind === "bill" ? ` · paid by ${d.users.filter((u) => u.paid).map(name).join(", ")}` : ""}</div>
        </div>
      </div>
      {d.kind === "bill" && (
        <div className="bc-lines">{d.users.filter((u) => u.owed).map((u) => <span key={u.id}><span className="bc-muted">{name(u)}</span><span className="mono">{rs(u.owed)}</span></span>)}</div>
      )}
      {(d.after.length > 0 || d.effect.length > 0) && (
        <div className="bc-effect bc-in"><Icon name="check" size={15} /><span>{(d.after.length ? d.after : d.effect).join(" · ")}</span></div>
      )}
      {err && <p className="bc-err" role="alert">{err}</p>}
      {d.can_undo && <div className="bc-acts"><button className="btn btn-secondary btn-sm" onClick={onUndo} disabled={busy}>Undo</button><span className="bc-muted bc-small">Undo for 10 min</span></div>}
    </div>
  );
}

export function BalanceCard() {
  const [b, setB] = useState<PakkaBalances | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api.pakkaBalances().then(setB).catch((e) => setErr((e as Error).message)); }, []);
  if (err) return <p className="bc-note err">{err}</p>;
  if (!b) return <div className="bill-card skeleton" aria-busy="true" />;
  const who = (id: string, n: string) => (id === "me" ? "You" : n);
  return (
    <div className="bal-card">
      <div className="bal-tiles">
        <div><span className="bc-muted bc-small">You'll get back</span><b className="in">{rs(b.get_back)}</b></div>
        <div><span className="bc-muted bc-small">You owe</span><b className="out">{rs(b.owe)}</b></div>
      </div>
      {b.groups.map((g) => {
        const max = Math.max(1, ...g.members.map((m) => Math.abs(m.net)));
        return (
          <div className="bal-group" key={g.id}>
            <div className="bc-lbl"><span>{g.name} · {g.members.length} people{g.simplified ? " · simplified" : ""}</span></div>
            {g.debts.length === 0 ? <p className="bc-muted bc-small">Everyone is settled up 🤝</p> : g.debts.map((x) => (
              <div className="bal-flow" key={`${x.from}-${x.to}`}>
                <span className="bal-who"><Avatar id={x.from} name={who(x.from, x.from_name)} />{who(x.from, x.from_name)}</span>
                <span className="bal-arrow" aria-label="pays" />
                <span className="bal-who"><Avatar id={x.to} name={who(x.to, x.to_name)} />{who(x.to, x.to_name)}</span>
                <b className={x.to === "me" ? "in" : x.from === "me" ? "out" : ""}>{rs(x.amount)}</b>
              </div>
            ))}
            <div className="bal-bars">
              {g.members.map((m) => (
                <div className="bal-bar" key={m.id}>
                  <span>{who(m.id, m.name)}</span>
                  <span className="bal-track"><i className={m.net >= 0 ? "pos" : "neg"} style={{ width: `${(Math.abs(m.net) / max) * 48}%` }} /></span>
                  <span className={`mono ${m.net > 0 ? "in" : m.net < 0 ? "out" : ""}`}>{m.net > 0 ? "+" : m.net < 0 ? "−" : ""}{rs(Math.abs(m.net))}</span>
                </div>
              ))}
            </div>
          </div>
        );
      })}
      {b.groups.length === 0 && <p className="bc-muted bc-small" style={{ padding: "0 16px 14px" }}>No groups yet: make one in the Pakka app (Groups &amp; splits).</p>}
    </div>
  );
}
