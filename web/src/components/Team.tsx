/* Team: the people Donna checks in with every evening, who is free when, the plan for the day, and the daily
   loop's switch, times and messages. The loop itself is donna/team_loop.py. */
import { useCallback, useEffect, useState } from "react";
import { api, type TeamDay, type TeamMember, type TeamOverview } from "../api";
import { Icon } from "../icons";
import { addDays, Avatar, clock, dayLabel, firstName, FreeBar, HourScale, MeetingRow, toMin, together } from "./Boards";
import { Dialog, DialogHead, Result, Switch, timeAgo, useToast } from "./ui";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MESSAGE_LABEL: Record<string, string> = {
  checkin: "Evening check-in", nudge: "Reminder to answer", thanks: "After they answer", brief: "Morning brief", rsvp: "“Can you join?”",
  reason: "Asking for the reason", reminder: "Before a meeting", booked: "A meeting was booked", debrief: "After a meeting",
  welcome: "Welcome to a board", passed_on: "An answer, sent to the board admin",
};
const jobText = (m: TeamMember) => m.job_hours.start && m.job_hours.end
  ? `job ${(m.job_hours.days ?? []).length === 5 && (m.job_hours.days ?? []).every((d) => d < 5) ? "Mon to Fri" : (m.job_hours.days ?? []).map((d) => DAYS[d]).join(", ")}, ${clock(toMin(m.job_hours.start))} to ${clock(toMin(m.job_hours.end))}`
  : "no fixed job hours";

export default function TeamPage({ onBoards }: { onBoards: () => void }) {
  const toast = useToast();
  const [t, setT] = useState<TeamOverview | null>(null);
  const [day, setDay] = useState("");
  const [dlg, setDlg] = useState<null | "new" | "loop" | TeamMember>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    try { setT(await api.team(day)); } catch (e) { toast((e as Error).message, "err"); }
  }, [day, toast]);
  useEffect(() => { load(); }, [load]);
  const act = async (fn: () => Promise<unknown>, done?: string | ((r: unknown) => [string, "ok" | "warn"])) => {
    setBusy(true);
    try {
      const r = await fn();
      if (typeof done === "string") toast(done); else if (done) toast(...done(r));
      await load();
    } catch (e) { toast((e as Error).message, "err"); }
    setBusy(false);
  };

  if (!t) return <div className="page boards"><span className="meta">Loading…</span></div>;
  const s = t.settings;
  const answered = t.team.filter((r) => r.answered).length;
  const waiting = t.team.filter((r) => !r.answered && r.checkin);
  const common = together(t.team);
  const ready = t.meetings.filter((m) => m.status === "suggested" && m.start);
  const isTomorrow = t.day === addDays(t.today, 1);
  return (
    <div className="page boards team">
      <div className="phead">
        <div>
          <h1>Team</h1>
          <p>The people who work on your client boards. Donna asks each of them every evening when they are free the next day, finds meeting
            times from the answers, and sends everyone the day's meetings in the morning.</p>
        </div>
        <div className="quick">
          <div className="seg" role="radiogroup" aria-label="Day">
            <button role="radio" aria-checked={t.day === t.today} className={t.day === t.today ? "on" : ""} onClick={() => setDay(t.today)}>Today</button>
            <button role="radio" aria-checked={isTomorrow} className={isTomorrow ? "on" : ""} onClick={() => setDay(addDays(t.today, 1))}>Tomorrow</button>
          </div>
          <button className="btn btn-primary" onClick={() => setDlg("new")}><Icon name="useradd" />Create a team member</button>
        </div>
      </div>

      <div className={`ci ${s.team_loop_enabled ? "on" : ""}`}>
        <Switch checked={s.team_loop_enabled} label="Daily loop" disabled={busy}
          onChange={(v) => act(() => api.saveSettings({ team_loop_enabled: v }), v ? "The daily loop is on." : "The daily loop is off.")} />
        <div className="grow">
          <b>{s.team_loop_enabled ? "The daily loop is on" : "The daily loop is off"}</b>
          <span className="meta">{s.team_loop_enabled
            ? `Check-in ${clock(toMin(s.team_checkin_time))} · one reminder ${clock(toMin(s.team_nudge_time))} · plan to you ${clock(toMin(s.team_plan_time))} · morning brief ${clock(toMin(s.team_brief_time))}`
            : "Donna messages nobody on her own until you switch it on. You can still ask people with the buttons here."}</span>
        </div>
        {t.team.length > 0 && <span className="pill off">{answered} of {t.team.length} answered for {dayLabel(t.day)}</span>}
        <button className="btn btn-secondary btn-sm" disabled={busy || !waiting.length}
          onClick={() => act(() => api.askTeam(waiting.map((w) => w.contact_id), t.day), (r) => {
            const out = r as { asked: string[]; skipped: string[] };
            return out.asked.length ? [`Asked ${out.asked.map(firstName).join(", ")} on WhatsApp.`, "ok"] : [`Nobody was asked. ${out.skipped.join("; ")}`, "warn"];
          })}><Icon name="send" />Ask now</button>
        <button className="btn btn-ghost btn-sm" onClick={() => setDlg("loop")}><Icon name="sliders" />Times and messages</button>
      </div>

      <div className="card">
        <h3>Who is free when · {dayLabel(t.day, true)}<span className="sp" />
          <span className="legend"><span><i className="f" />Free (they said so)</span><span><i className="m" />In a meeting</span><span><i className="g" />Usual pattern, not confirmed</span></span></h3>
        {t.team.length === 0 ? (
          <p className="meta">No team members yet. Create one with their WhatsApp number and email; then add them to a board.</p>
        ) : (
          <div className="avgrid">
            <div className="avrow head"><span /><HourScale span={t.window} /><span /></div>
            {t.team.map((r) => (
              <AvailabilityRow key={r.contact_id} r={r} t={t} editing={editing === r.contact_id} onEdit={(on) => setEditing(on ? r.contact_id : null)}
                onSave={(text) => act(() => api.setMemberAvailability(r.contact_id, t.day, text), "Saved.").then(() => setEditing(null))} />
            ))}
          </div>
        )}
        {t.team.length > 1 && answered > 0 && (
          <p className="common">{common.length ? <>Free together: <b>{common.map(([a, b]) => `${clock(a)} – ${clock(b)}`).join(", ")}</b></> : "No time in common from the answers so far."}</p>
        )}
      </div>

      <div className="two-cards">
        <div className="card">
          <h3><Icon name="bulb" size={15} />Meetings for {dayLabel(t.day)}<span className="sp" />
            {ready.length > 1 && <button className="linkbtn" disabled={busy} onClick={() => act(async () => { for (const m of ready) await api.bookMeeting(m.id); }, "Booked.")}>Approve all</button>}
            <button className="linkbtn" disabled={busy} onClick={() => act(() => api.planTeam(t.day), (r) => {
              const n = (r as { meetings: unknown[] }).meetings.length;
              return n ? [`Looked for times for ${n} meeting${n === 1 ? "" : "s"}.`, "ok"] : ["No meeting is waiting for a time on this day.", "warn"];
            })}>Find times</button></h3>
          {t.meetings.length === 0 ? <p className="meta">Nothing planned. Schedule a Meet from a <button className="linkbtn" onClick={onBoards}>client board</button>.</p>
            : t.meetings.map((m) => <MeetingRow key={m.id} m={m} showBoard showDay={false} onChanged={load} />)}
          {t.waiting.filter((m) => m.day !== t.day).length > 0 && (<>
            <h3 className="sub">Waiting for your OK on other days</h3>
            {t.waiting.filter((m) => m.day !== t.day).map((m) => <MeetingRow key={m.id} m={m} showBoard onChanged={load} />)}
          </>)}
          <p className="foot">Times come from the answers above and your Google Calendar. Approving creates the Google Meet, emails the invites
            and sends the link to each person on WhatsApp.</p>
        </div>
        <div className="card">
          <h3>Members<span className="sp" /><span className="meta">{t.team.length}</span></h3>
          {t.team.map((m) => (
            <div key={m.contact_id} className="mem">
              <Avatar name={m.name} size={36} />
              <div className="grow"><b>{m.name}</b>{m.title && <span className="meta"> · {m.title}</span>}
                <small>{m.boards.length ? `on ${m.boards.length} board${m.boards.length === 1 ? "" : "s"}` : "on no board yet"} · {jobText(m)}</small>
                {!m.reachable && <small className="warn">Donna can't message them: {m.phone ? "they are paused or switched off in Contacts" : "no WhatsApp number"}.</small>}
                {!m.email && <small className="warn">No email, so no calendar invite.</small>}
              </div>
              <button className="btn btn-ghost btn-sm" onClick={() => setDlg(m)}>Edit</button>
            </div>
          ))}
          <div className="foot"><button className="btn btn-secondary btn-sm" onClick={() => setDlg("new")}><Icon name="useradd" />Create a team member</button>
            <span className="meta">Then add them to a board from the board's People tab.</span></div>
        </div>
      </div>

      {dlg === "new" && <MemberDialog candidates={t.candidates} onClose={() => setDlg(null)} onSaved={() => { setDlg(null); load(); }} />}
      {dlg && typeof dlg === "object" && <MemberDialog member={dlg} candidates={[]} onClose={() => setDlg(null)} onSaved={() => { setDlg(null); load(); }} />}
      {dlg === "loop" && <LoopDialog t={t} onClose={() => { setDlg(null); load(); }} />}
    </div>
  );
}

function AvailabilityRow({ r, t, editing, onEdit, onSave }: { r: TeamDay; t: TeamOverview; editing: boolean; onEdit: (on: boolean) => void; onSave: (text: string) => void }) {
  const [text, setText] = useState("");
  const busy = t.meetings.filter((m) => m.start && m.status !== "cancelled" && m.attendees.some((a) => a.contact_id === r.contact_id))
    .map((m): [number, number] => [toMin(m.start), toMin(m.start) + m.minutes]);
  return (
    <div className="avrow">
      <span className="bwho"><Avatar name={r.name} size={26} /><span>{r.name}<small>{r.answered ? `said: ${r.raw || r.text}` : r.asked ? "asked, no answer yet" : r.checkin ? "not asked yet" : "check-in off"}</small></span></span>
      <FreeBar span={t.window} free={r.slots} guess={r.guess} busy={busy} />
      {editing ? (
        <form className="avedit" onSubmit={(e) => { e.preventDefault(); if (text.trim()) onSave(text); }}>
          <input className="input" autoFocus value={text} placeholder="7 – 9 pm, or not free" aria-label={`Free time for ${r.name}`}
            onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Escape" && onEdit(false)} />
          <button className="btn btn-primary btn-sm" disabled={!text.trim()}>Save</button>
        </form>
      ) : (
        <button className={`pill ${r.answered ? "ok" : "warn"} pill-btn`} title="Enter their free time yourself" onClick={() => { setText(""); onEdit(true); }}>
          {r.answered ? r.text : "Not answered"}<Icon name="pen" size={11} /></button>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ create or edit a team member */
function MemberDialog({ member, candidates, onClose, onSaved }: {
  member?: TeamMember; candidates: { id: string; name: string }[]; onClose: () => void; onSaved: () => void;
}) {
  const toast = useToast();
  const jh = member?.job_hours ?? {};
  const [from, setFrom] = useState<"new" | "contact">("new");
  const [f, setF] = useState({
    contact_id: candidates[0]?.id ?? "", name: member?.name ?? "", phone: "", email: member?.email ?? "", title: member?.title ?? "",
    job: Boolean(jh.start), days: jh.days ?? [0, 1, 2, 3, 4], start: jh.start ?? "10:00", end: jh.end ?? "19:00", checkin: member?.checkin ?? true,
  });
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const job_hours = f.job ? { days: f.days, start: f.start, end: f.end } : {};
  const save = async () => {
    setSaving(true);
    setErr(null);
    try {
      if (member) await api.updateMember(member.contact_id, { name: f.name, email: f.email, title: f.title, job_hours, checkin: f.checkin });
      else if (from === "contact") await api.createMember({ contact_id: f.contact_id, email: f.email, title: f.title, job_hours, checkin: f.checkin });
      else await api.createMember({ name: f.name, phone: f.phone, email: f.email, title: f.title, job_hours, checkin: f.checkin });
      toast(member ? "Saved." : "Team member created. Add them to a board from the board's People tab.");
      onSaved();
    } catch (e) { setErr((e as Error).message); setSaving(false); }
  };
  const remove = async () => {
    try { await api.removeMember(member!.contact_id); toast(`${member!.name} is no longer on the team. They stay in Contacts.`); onSaved(); }
    catch (e) { setErr((e as Error).message); }
  };
  const valid = member ? f.name.trim() : from === "contact" ? f.contact_id : f.name.trim() && f.phone.trim();
  return (
    <Dialog open onClose={onClose} labelledBy="tm-title" className="task-dlg">
      <div className="dlg">
        <DialogHead id="tm-title" eyebrow="Team" title={member ? member.name : "Create a team member"} onClose={onClose} />
        <div className="dlg-body">
          {!member && candidates.length > 0 && (
            <div className="seg" role="radiogroup" aria-label="Who">
              <button role="radio" aria-checked={from === "new"} className={from === "new" ? "on" : ""} onClick={() => setFrom("new")}>A new person</button>
              <button role="radio" aria-checked={from === "contact"} className={from === "contact" ? "on" : ""} onClick={() => setFrom("contact")}>Someone in Contacts</button>
            </div>
          )}
          {!member && from === "contact" ? (
            <div className="field"><label htmlFor="tm-c">Contact</label>
              <select className="select" id="tm-c" value={f.contact_id} onChange={(e) => setF({ ...f, contact_id: e.target.value })}>
                {candidates.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></div>
          ) : (
            <div className="two">
              <div className="field"><label htmlFor="tm-n">Name</label>
                <input className="input" id="tm-n" autoFocus value={f.name} placeholder="Rohan Kulkarni" onChange={(e) => setF({ ...f, name: e.target.value })} /></div>
              {member
                ? <div className="field"><label>WhatsApp</label><span className="input mono ro">{member.phone ? `+${member.phone}` : "none (add it in Contacts)"}</span></div>
                : <div className="field"><label htmlFor="tm-p">WhatsApp number</label>
                  <input className="input mono" id="tm-p" value={f.phone} placeholder="+91 98123 45678" onChange={(e) => setF({ ...f, phone: e.target.value })} /></div>}
            </div>
          )}
          <div className="two">
            <div className="field"><label htmlFor="tm-e">Email</label>
              <input className="input" id="tm-e" type="email" value={f.email} placeholder="for calendar invites" onChange={(e) => setF({ ...f, email: e.target.value })} /></div>
            <div className="field"><label htmlFor="tm-t">What they do</label>
              <input className="input" id="tm-t" value={f.title} placeholder="Backend, Design…" onChange={(e) => setF({ ...f, title: e.target.value })} /></div>
          </div>
          <div className="srow"><div className="grow"><b>Has a day job</b><span>Used as their usual busy hours when they haven't answered the check-in.</span></div>
            <Switch checked={f.job} label="Has a day job" onChange={(v) => setF({ ...f, job: v })} /></div>
          {f.job && (
            <div className="jobhours">
              <div className="daychips">{DAYS.map((d, i) => (
                <button key={d} type="button" role="checkbox" aria-checked={f.days.includes(i)} className={f.days.includes(i) ? "on" : ""}
                  onClick={() => setF({ ...f, days: f.days.includes(i) ? f.days.filter((x) => x !== i) : [...f.days, i].sort() })}>{d}</button>
              ))}</div>
              <input className="input" type="time" aria-label="Job starts" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} />
              <span className="meta">to</span>
              <input className="input" type="time" aria-label="Job ends" value={f.end} onChange={(e) => setF({ ...f, end: e.target.value })} />
            </div>
          )}
          <div className="srow"><div className="grow"><b>Evening check-in</b><span>Donna asks them each evening when they are free the next day.</span></div>
            <Switch checked={f.checkin} label="Evening check-in" onChange={(v) => setF({ ...f, checkin: v })} /></div>
          {!member && <span className="help">Donna can message a team member first (check-ins, briefs, reminders). The first message introduces her once.</span>}
          {err && <Result kind="err">{err}</Result>}
        </div>
        <div className="dlg-foot">
          {member && (confirm
            ? <><button className="btn btn-danger btn-sm" onClick={remove}>Remove from the team</button><button className="btn btn-ghost btn-sm" onClick={() => setConfirm(false)}>Keep</button></>
            : <button className="btn btn-ghost btn-sm" onClick={() => setConfirm(true)}>Remove…</button>)}
          <span className="grow" />
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={!valid || saving} onClick={save}>{member ? "Save" : "Create team member"}</button>
        </div>
      </div>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ the daily loop: times and messages */
function LoopDialog({ t, onClose }: { t: TeamOverview; onClose: () => void }) {
  const toast = useToast();
  const [s, setS] = useState(t.settings);
  const [msgs, setMsgs] = useState(Object.fromEntries(Object.entries(t.messages).map(([k, v]) => [k, v.text])));
  const [which, setWhich] = useState("checkin");
  const [err, setErr] = useState<string | null>(null);
  const save = async () => {
    setErr(null);
    try {
      await api.saveSettings({ team_checkin_time: s.team_checkin_time, team_nudge_time: s.team_nudge_time, team_plan_time: s.team_plan_time,
        team_brief_time: s.team_brief_time, team_days: s.team_days, team_reminder_minutes: s.team_reminder_minutes, board_ai_suggestions: s.board_ai_suggestions,
        board_admins_book: s.board_admins_book });
      await api.saveTeamMessages(msgs);
      toast("Saved.");
      onClose();
    } catch (e) { setErr((e as Error).message); }
  };
  const time = (key: "team_checkin_time" | "team_nudge_time" | "team_plan_time" | "team_brief_time", label: string, hint: string) => (
    <div className="field"><label htmlFor={key}>{label}</label>
      <input className="input" id={key} type="time" value={s[key]} onChange={(e) => setS({ ...s, [key]: e.target.value })} />
      <span className="help">{hint}{t.runs[key.replace("team_", "").replace("_time", "")] ? ` Ran ${timeAgo(t.runs[key.replace("team_", "").replace("_time", "")])}.` : ""}</span></div>
  );
  return (
    <Dialog open onClose={onClose} labelledBy="lp-title" className="task-dlg">
      <div className="dlg">
        <DialogHead id="lp-title" eyebrow="Team" title="The daily loop" onClose={onClose} />
        <div className="dlg-body">
          <div className="two">
            {time("team_checkin_time", "Evening check-in", "“When are you free tomorrow?”")}
            {time("team_nudge_time", "One reminder", "Only to people who haven't answered.")}
          </div>
          <div className="two">
            {time("team_plan_time", "The plan, to you", "Tomorrow's meetings with times, for your OK.")}
            {time("team_brief_time", "Morning brief", "Today's meetings with the Meet link, and “Can you join?”")}
          </div>
          <div className="field"><label>Days the check-in goes out</label>
            <div className="daychips">{DAYS.map((d, i) => (
              <button key={d} type="button" role="checkbox" aria-checked={s.team_days.includes(i)} className={s.team_days.includes(i) ? "on" : ""}
                onClick={() => setS({ ...s, team_days: s.team_days.includes(i) ? s.team_days.filter((x) => x !== i) : [...s.team_days, i].sort() })}>{d}</button>
            ))}</div></div>
          <div className="two">
            <div className="field"><label htmlFor="lp-rem">Reminder before a meeting</label>
              <select className="select" id="lp-rem" value={s.team_reminder_minutes} onChange={(e) => setS({ ...s, team_reminder_minutes: Number(e.target.value) })}>
                <option value={0}>No reminder</option>{[5, 10, 15, 30, 60].map((n) => <option key={n} value={n}>{n} minutes before</option>)}</select></div>
            <div className="srow tight"><div className="grow"><b>AI suggestions</b><span>“Refresh” on a board may use one model call.</span></div>
              <Switch checked={s.board_ai_suggestions} label="AI suggestions" onChange={(v) => setS({ ...s, board_ai_suggestions: v })} /></div>
          </div>
          <div className="srow"><div className="grow"><b>Board admins book meetings</b>
            <span>A board admin's meeting from WhatsApp is booked right away with the team, and you are told. Off: it waits for your OK.</span></div>
            <Switch checked={s.board_admins_book} label="Board admins book meetings" onChange={(v) => setS({ ...s, board_admins_book: v })} /></div>
          <div className="field"><label htmlFor="lp-msg">Messages</label>
            <select className="select" id="lp-which" aria-label="Which message" value={which} onChange={(e) => setWhich(e.target.value)}>
              {Object.keys(t.messages).map((k) => <option key={k} value={k}>{MESSAGE_LABEL[k] ?? k}</option>)}</select>
            <textarea className="input textarea" id="lp-msg" rows={3} value={msgs[which]} onChange={(e) => setMsgs({ ...msgs, [which]: e.target.value })} />
            <span className="help">Words in {"{braces}"} are filled in by Donna. {msgs[which] !== t.messages[which].default
              && <button className="linkbtn" onClick={() => setMsgs({ ...msgs, [which]: t.messages[which].default })}>Use the original</button>}</span></div>
          {err && <Result kind="err">{err}</Result>}
        </div>
        <div className="dlg-foot">
          <span className="meta grow">These messages are sent by code, without a model call.</span>
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" onClick={save}>Save</button>
        </div>
      </div>
    </Dialog>
  );
}
