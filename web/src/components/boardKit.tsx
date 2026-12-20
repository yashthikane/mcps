/* What the client-board pages share (Boards.tsx the gallery, Board.tsx one board, Team.tsx): time helpers, avatars,
   the free-time bar, a meeting row, covers and pictures, and the "Schedule a Meet" dialog. */
import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { api, type BoardFull, type BoardMeeting, type BoardPerson, type Slot, type TeamDay } from "../api";
import { Icon } from "../icons";
import { CoverArt, hasCover, hasPicture, PictureArt } from "./boardArt";
import { initialOf, tileColour } from "./Contacts";
import { Dialog, DialogHead, Result, useToast } from "./ui";

export const clock = (m: number) => {
  const h = Math.floor(m / 60), mm = m % 60;
  return `${h % 12 || 12}${mm ? `:${String(mm).padStart(2, "0")}` : ""} ${h % 24 < 12 ? "am" : "pm"}`;
};
export const toMin = (hhmm: string) => { const [h, m] = hhmm.split(":").map(Number); return h * 60 + (m || 0); };
export const dayLabel = (day: string, long = false) => new Date(`${day}T12:00:00`).toLocaleDateString("en-GB",
  long ? { weekday: "long", day: "numeric", month: "long" } : { weekday: "short", day: "numeric", month: "short" });
export const addDays = (day: string, n: number) => {
  const d = new Date(`${day}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};
export const imageUrl = (name: string) => `/api/v1/board-images/${name}`;
/** "Rohan Kulkarni" → "Rohan"; a title stays with the name ("Dr. Meera Joshi" → "Dr. Meera"). */
export const firstName = (name: string) => {
  const parts = name.trim().split(/\s+/);
  return (parts[0]?.endsWith(".") && parts[1] ? `${parts[0]} ${parts[1]}` : parts[0]) || name;
};

export function Avatar({ name, size = 26, src, className = "" }: { name: string; size?: number; src?: string; className?: string }) {
  return (
    <span className={`b-av ${className}`} title={name} style={{ width: size, height: size, fontSize: Math.round(size * 0.45), background: src ? undefined : tileColour(name) }}>
      {src ? <img src={src} alt="" /> : initialOf(name)}
    </span>
  );
}

/** A day as a bar: free time they gave (green), their usual pattern when they didn't answer (dashed), meetings (blue). */
export function FreeBar({ span: [a, b], free = [], guess = [], busy = [] }: { span: Slot; free?: Slot[]; guess?: Slot[]; busy?: Slot[] }) {
  const pos = ([s, e]: Slot): CSSProperties => ({
    left: `${((Math.max(s, a) - a) / (b - a)) * 100}%`, width: `${(Math.max(0, Math.min(e, b) - Math.max(s, a)) / (b - a)) * 100}%`,
  });
  return (
    <div className="freebar">
      {guess.map((s, i) => <i key={`g${i}`} className="g" style={pos(s)} title={`Usually free ${clock(s[0])} – ${clock(s[1])}`} />)}
      {free.map((s, i) => <i key={`f${i}`} className="f" style={pos(s)} title={`Free ${clock(s[0])} – ${clock(s[1])}`} />)}
      {busy.map((s, i) => <i key={`m${i}`} className="m" style={pos(s)} title={`Meeting ${clock(s[0])} – ${clock(s[1])}`} />)}
    </div>
  );
}

export function HourScale({ span: [a, b] }: { span: Slot }) {
  const marks: number[] = [];
  for (let m = Math.ceil(a / 180) * 180; m <= b; m += 180) marks.push(m);
  return <div className="hours" aria-hidden="true">{marks.map((m) => <span key={m} style={{ left: `${((m - a) / (b - a)) * 100}%` }}>{clock(m)}</span>)}</div>;
}

export const meetingSpan = (m: BoardMeeting): Slot[] => (m.start && m.status !== "cancelled" ? [[toMin(m.start), toMin(m.start) + m.minutes]] : []);

/** The time everyone has in common (only from real answers). */
export function together(rows: TeamDay[]): Slot[] {
  const answered = rows.filter((r) => r.answered);
  if (!answered.length) return [];
  return answered.slice(1).reduce<Slot[]>((acc, r) => {
    const out: Slot[] = [];
    for (const [a1, b1] of acc) for (const [a2, b2] of r.slots) if (Math.min(b1, b2) - Math.max(a1, a2) >= 15) out.push([Math.max(a1, a2), Math.min(b1, b2)]);
    return out;
  }, answered[0].slots);
}

const RSVP_MARK = { yes: "✓", late: "◔", no: "✕" } as const;

export function MeetingRow({ m, showBoard, showDay = true, onChanged, readOnly }: {
  m: BoardMeeting; showBoard?: boolean; showDay?: boolean; onChanged: () => void;
  readOnly?: boolean;   // a teammate: they see it and join it; approving and cancelling are the super admin's
}) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const run = async (what: "book" | "cancel" | "place") => {
    setBusy(true);
    try {
      if (what === "place") {
        const r = await api.placeMeeting(m.id);
        toast(r.start ? `${r.title}: ${r.when}` : r.note || "No time fits everyone yet.", r.start ? "ok" : "warn");
      } else {
        const r = what === "book" ? await api.bookMeeting(m.id) : await api.cancelMeeting(m.id);
        toast(r.message, r.ok ? "ok" : "err");
      }
      onChanged();
    } catch (e) { toast((e as Error).message, "err"); }
    setBusy(false);
  };
  const live = m.status === "suggested" || m.status === "booked";
  return (
    <div className={`mrow ${m.status}`}>
      <span className="tm">{m.start ? clock(toMin(m.start)) : "No time"}<small>{m.minutes} min</small></span>
      <div className="grow">
        <b>{m.title}</b>{showBoard && m.board_name && <span className="meta"> · {m.board_name}</span>}
        {m.status === "suggested" && <span className="pill warn">{readOnly ? "Waiting to be confirmed" : "Waiting for you"}</span>}
        {m.status === "done" && <span className="pill off">Done</span>}
        <small>
          {showDay && <>{dayLabel(m.day)} · </>}
          {m.attendees.map((a, i) => {
            const r = a.contact_id ? m.rsvps[a.contact_id] : undefined;
            return <span key={i} className={`att ${r?.answer ?? ""}`}>{firstName(a.name)}{r ? ` ${RSVP_MARK[r.answer]}` : ""}{a.kind === "client" ? " (client)" : ""}</span>;
          })}
        </small>
        {m.attendees.map((a) => {
          const r = a.contact_id ? m.rsvps[a.contact_id] : undefined;
          return r?.answer === "no" ? <div key={a.contact_id} className="reason">{a.name} can't join{r.reason ? `: “${r.reason}”` : ""}</div> : null;
        })}
        {m.status === "suggested" && m.note && <small className="why">{m.note}</small>}
        {m.status === "suggested" && m.requested_by && m.requested_by !== "You" && <small className="why">Asked for by {m.requested_by}</small>}
      </div>
      {live && readOnly && m.status === "booked" && m.meet_link && (
        <div className="acts"><a className="btn btn-secondary btn-sm" href={m.meet_link} target="_blank" rel="noreferrer"><Icon name="video" />Join</a></div>
      )}
      {live && !readOnly && (
        <div className="acts">
          {m.status === "suggested" && m.start && <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => run("book")}>Approve</button>}
          {m.status === "suggested" && !m.start && <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => run("place")}>Find a time</button>}
          {m.status === "booked" && m.meet_link && <a className="btn btn-secondary btn-sm" href={m.meet_link} target="_blank" rel="noreferrer"><Icon name="video" />Join</a>}
          <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => run("cancel")}>Cancel</button>
        </div>
      )}
    </div>
  );
}

/** A board's cover: a built-in drawing ("builtin:<id>"), an older plain gradient, or the photo that was uploaded. */
export function Cover({ cover, className = "", children }: { cover: string; className?: string; children?: ReactNode }) {
  const builtin = cover.startsWith("builtin:") ? cover.slice(8) : cover ? "" : "aurora";
  const art = !!builtin && hasCover(builtin);
  return (
    <div className={`cv ${builtin && !art ? `cv-${builtin}` : ""} ${className}`} style={builtin ? undefined : { backgroundImage: `url(${imageUrl(cover)})` }}>
      {art && <CoverArt id={builtin} />}
      {children}
    </div>
  );
}

/** A board's profile picture: a built-in one ("builtin:em:clinic"), the uploaded one, or its first letter. */
export function BoardIcon({ name, icon, size }: { name: string; icon: string; size: number }) {
  const builtin = icon.startsWith("builtin:") ? icon.slice(8) : "";
  if (builtin && hasPicture(builtin)) return <span className="b-av b-pic" title={name} style={{ width: size, height: size }}><PictureArt id={builtin} name={name} /></span>;
  return <Avatar name={name} size={size} className="b-pic" src={icon && !builtin ? imageUrl(icon) : undefined} />;
}

/* ------------------------------------------------------------------ schedule a Meet */
const LENGTHS = [15, 30, 45, 60, 90];

export function ScheduleMeet({ board, boards, today, day, title = "", start, onClose, onDone, asks }: {
  board?: BoardFull; boards?: { id: string; name: string }[]; today: string; day?: string; title?: string;
  start?: string;   // HH:MM: opens on "I'll pick" with this time
  onClose: () => void; onDone: () => void;
  asks?: "ask" | "book";   // a teammate: the board's whole team is invited; "book" (a board admin) books it, "ask" waits for the super admin
}) {
  const toast = useToast();
  const [bid, setBid] = useState(board?.id ?? boards?.[0]?.id ?? "");
  const [people, setPeople] = useState<BoardPerson[]>(board?.people ?? []);
  const [picked, setPicked] = useState<Set<number>>(new Set((board?.people ?? []).filter((p) => p.kind === "team").map((p) => p.id)));
  const [f, setF] = useState({ title, day: day ?? addDays(today, 1), minutes: 30, mode: (start ? "me" : "donna") as "donna" | "me", start: start ?? "20:00" });
  const [proposal, setProposal] = useState<BoardMeeting | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (board || !bid) return;
    let on = true;
    api.board(bid).then((b) => {
      if (!on) return;
      setPeople(b.people);
      setPicked(new Set(b.people.filter((p) => p.kind === "team").map((p) => p.id)));
    }).catch(() => {});
    return () => { on = false; };
  }, [bid, board]);

  const toggle = (id: number) => setPicked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const guard = async (fn: () => Promise<void>) => {
    setBusy(true);
    setErr(null);
    try { await fn(); } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  const submit = () => guard(async () => {
    if (asks) {
      const r = await api.createMeeting(bid, { title: f.title, day: f.day, minutes: f.minutes, start: f.mode === "me" ? f.start : "" });
      toast(r.message, r.ok ? "ok" : "warn");
      return onDone();
    }
    const r = await api.createMeeting(bid, { title: f.title, day: f.day, minutes: f.minutes, people: [...picked],
      start: f.mode === "me" ? f.start : "", book: f.mode === "me" });
    if (f.mode === "me") {
      if (r.ok) { toast(r.message); onDone(); } else { setProposal(r.meeting); setErr(r.message); }
    } else setProposal(r.meeting);
  });
  const book = (start?: string) => guard(async () => {
    const r = await api.bookMeeting(proposal!.id, start ? { start } : {});
    if (r.ok) { toast(r.message); onDone(); } else setErr(r.message);
  });
  const discard = () => guard(async () => { await api.cancelMeeting(proposal!.id); onDone(); });

  const team = people.filter((p) => p.kind === "team"), clients = people.filter((p) => p.kind === "client");
  return (
    <Dialog open onClose={proposal ? onDone : onClose} labelledBy="sm-title" className="task-dlg">
      <div className="dlg">
        <DialogHead id="sm-title" eyebrow="Google Meet" title={asks === "ask" ? "Ask for a meeting" : "Schedule a Meet"} onClose={proposal ? onDone : onClose} />
        {!proposal ? (
          <div className="dlg-body">
            {!board && boards && (
              <div className="field"><label htmlFor="sm-board">Board</label>
                <select className="select" id="sm-board" value={bid} onChange={(e) => setBid(e.target.value)}>
                  {boards.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></div>
            )}
            <div className="field"><label htmlFor="sm-t">What is it about?</label>
              <input className="input" id="sm-t" autoFocus value={f.title} placeholder="Quotation review" onChange={(e) => setF({ ...f, title: e.target.value })} /></div>
            <div className="two">
              <div className="field"><label htmlFor="sm-d">Day</label>
                <input className="input" id="sm-d" type="date" min={today} value={f.day} onChange={(e) => setF({ ...f, day: e.target.value })} /></div>
              <div className="field"><label htmlFor="sm-l">Length</label>
                <select className="select" id="sm-l" value={f.minutes} onChange={(e) => setF({ ...f, minutes: Number(e.target.value) })}>
                  {LENGTHS.map((n) => <option key={n} value={n}>{n} minutes</option>)}</select></div>
            </div>
            <div className="field"><label>Time</label>
              <div className="seg" role="radiogroup" aria-label="Time">
                <button type="button" role="radio" aria-checked={f.mode === "donna"} className={f.mode === "donna" ? "on" : ""} onClick={() => setF({ ...f, mode: "donna" })}>Donna finds it</button>
                <button type="button" role="radio" aria-checked={f.mode === "me"} className={f.mode === "me" ? "on" : ""} onClick={() => setF({ ...f, mode: "me" })}>I'll pick</button>
              </div>
              {f.mode === "me"
                ? <input className="input" type="time" aria-label="Start time" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} />
                : <span className="help">{asks ? "The first time when everyone on the board is free, from their answers to Donna."
                  : "The first time when everyone is free, from their check-in answers and your Google Calendar. You confirm before it is booked."}</span>}
            </div>
            {asks ? <span className="help">{asks === "book" ? "Everyone on this board's team is invited, and it is booked straight away. The super admin is told."
              : "Everyone on this board's team is invited. It waits for the super admin to confirm; then everyone gets the Meet link."}</span>
            : <div className="field"><label>Who</label>
              <div className="who-list">
                <span className="who-chip on"><Avatar name="You" size={20} />You</span>
                {team.map((p) => (
                  <button key={p.id} type="button" role="checkbox" aria-checked={picked.has(p.id)} className={`who-chip ${picked.has(p.id) ? "on" : ""}`} onClick={() => toggle(p.id)}>
                    <Avatar name={p.name} size={20} />{p.name}</button>
                ))}
                {clients.map((p) => (
                  <button key={p.id} type="button" role="checkbox" aria-checked={picked.has(p.id)} className={`who-chip client ${picked.has(p.id) ? "on" : ""}`}
                    disabled={!p.email} title={p.email ? "Invited by email" : "No email saved for this person"} onClick={() => toggle(p.id)}>
                    <Avatar name={p.name} size={20} />{p.name} · client</button>
                ))}
              </div>
              <span className="help">Team members get the Meet link on WhatsApp and a calendar invite. Client people only get the email invite.</span></div>}
            {err && <Result kind="err">{err}</Result>}
          </div>
        ) : (
          <div className="dlg-body">
            <div className="proposal">
              <Icon name={proposal.start ? "caladd" : "time"} size={20} />
              <div>
                <b>{proposal.title}</b>
                <span>{proposal.start ? `${proposal.when} · ${proposal.minutes} min` : `${dayLabel(proposal.day)} · no time fits everyone yet`}</span>
                {proposal.note && <small>{proposal.note}</small>}
              </div>
            </div>
            {!proposal.start && (
              <div className="field"><label htmlFor="sm-own">Pick the time yourself</label>
                <input className="input" id="sm-own" type="time" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} />
                <span className="help">Or keep it waiting: Donna looks again after the evening check-in.</span></div>
            )}
            {err && <Result kind="err">{err}</Result>}
          </div>
        )}
        <div className="dlg-foot">
          {!proposal ? (<>
            <span className="grow" />
            <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
            <button className="btn btn-primary" disabled={busy || !bid || !f.day} onClick={submit}>{asks === "ask" ? "Ask for it" : asks ? "Schedule it" : f.mode === "me" ? "Book and send invites" : "Find a time"}</button>
          </>) : (<>
            <button className="btn btn-ghost" disabled={busy} onClick={discard}>Discard</button>
            <span className="grow" />
            <button className="btn btn-secondary" disabled={busy} onClick={onDone}>Keep it waiting</button>
            <button className="btn btn-primary" disabled={busy} onClick={() => book(proposal.start ? undefined : f.start)}>Book and send invites</button>
          </>)}
        </div>
      </div>
    </Dialog>
  );
}
