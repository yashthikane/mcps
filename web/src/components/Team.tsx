/* Team: the people Donna works with. Each has a workspace role (what the role may do is the table in "Roles and
   rights", donna/roles.py) and joins on Telegram with a one-time link. Below: who is free when, the plan for the
   day, and the daily loop's switch, times and messages (donna/team_loop.py). */
import { useCallback, useEffect, useState } from "react";
import { api, type InviteLink, type Me, type RightSpec, type RightValue, type RoleRights, type TeamDay, type TeamMember, type TeamOverview, type WebAccess } from "../api";
import { OwnLoginDialog } from "./Auth";
import { Icon } from "../icons";
import { addDays, Avatar, clock, dayLabel, firstName, FreeBar, HourScale, MeetingRow, toMin, together } from "./Boards";
import { Dialog, DialogHead, Result, Switch, timeAgo, useToast } from "./ui";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MESSAGE_LABEL: Record<string, string> = {
  checkin: "Evening check-in", nudge: "Reminder to answer", thanks: "After they answer", brief: "Morning brief", rsvp: "“Can you join?”",
  reason: "Asking for the reason", reminder: "Before a meeting", booked: "A meeting was booked", debrief: "After a meeting",
  welcome: "Welcome to a board", passed_on: "An answer, sent to the board admin", joined: "After they join with their link",
};
/** A right's value in words: "Yes", "Needs your OK", "80". */
const shown = (spec: RightSpec, v: RightValue | undefined) =>
  spec.kind === "switch" ? (v ? "Yes" : "No") : spec.kind === "choice" ? spec.values?.[String(v)] ?? String(v) : String(v ?? 0);
const jobText = (m: TeamMember) => m.job_hours.start && m.job_hours.end
  ? `job ${(m.job_hours.days ?? []).length === 5 && (m.job_hours.days ?? []).every((d) => d < 5) ? "Mon to Fri" : (m.job_hours.days ?? []).map((d) => DAYS[d]).join(", ")}, ${clock(toMin(m.job_hours.start))} to ${clock(toMin(m.job_hours.end))}`
  : "no fixed job hours";

export default function TeamPage({ onBoards, me }: { onBoards: () => void; me?: Me | null }) {
  const toast = useToast();
  const [t, setT] = useState<TeamOverview | null>(null);
  const [day, setDay] = useState("");
  const [dlg, setDlg] = useState<null | "new" | "loop" | "roles" | "telegram" | "login" | TeamDay>(null);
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
  if (t.me) return <OwnTeam t={t} onDay={setDay} onBoards={onBoards} onSave={(text) => act(() => api.setMemberAvailability(t.me!.contact_id, t.day, text), "Saved.")} />;
  const s = t.settings;
  const signIns = t.team.filter((m) => m.web?.active).length;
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
          <p>The people Donna works with. Each has a role that decides what they may do with her; she asks them every evening when they
            are free the next day, finds meeting times from the answers, and sends everyone the day's meetings in the morning.</p>
        </div>
        <div className="quick">
          <div className="seg" role="radiogroup" aria-label="Day">
            <button role="radio" aria-checked={t.day === t.today} className={t.day === t.today ? "on" : ""} onClick={() => setDay(t.today)}>Today</button>
            <button role="radio" aria-checked={isTomorrow} className={isTomorrow ? "on" : ""} onClick={() => setDay(addDays(t.today, 1))}>Tomorrow</button>
          </div>
          <button className="btn btn-primary" onClick={() => setDlg("new")}><Icon name="useradd" />Create a team member</button>
        </div>
      </div>

      <div className="ci tgs">
        <span className="tg-ic"><Icon name="send" size={16} /></span>
        <div className="grow">
          <b>Donna on Telegram{t.telegram.username ? ` · @${t.telegram.username}` : ""}</b>
          <span className="meta">{t.telegram.connected
            ? `To your team she is “Donna, ${t.agent_line}”. Each teammate joins with a one-time link from their profile, and gets what their role allows.`
            : "Connect her Telegram bot in Connections. Then each teammate joins with a one-time link and gets what their role allows."}</span>
        </div>
        {t.telegram.connected && <span className={`pill ${t.telegram.owner_linked ? "ok" : "warn"}`}>{t.telegram.owner_linked ? "Your Telegram is linked" : "Your Telegram isn't linked"}</span>}
        <button className="btn btn-ghost btn-sm" onClick={() => setDlg("telegram")}><Icon name="link" />{t.telegram.owner_linked ? "Name and link" : "Link my Telegram"}</button>
        <button className="btn btn-secondary btn-sm" onClick={() => setDlg("roles")}><Icon name="shield" />Roles and rights</button>
      </div>

      <div className="ci tgs">
        <span className="tg-ic web-ic"><Icon name="globe" size={16} /></span>
        <div className="grow">
          <b>The web app{t.login?.enabled ? " · sign-in is on" : " · no sign-in yet"}</b>
          <span className="meta">{t.login?.enabled
            ? `You sign in as ${t.login.email}. ${signIns ? `${signIns} of ${t.team.length} teammates can sign in` : "No teammate can sign in yet"}: give each one a link from their profile. They get their boards, tasks, the team and their own connections, by their role.`
            : "Right now anyone who can open this address is you. Create your sign-in first; then each teammate gets a link from their profile and works here with the rights of their role."}</span>
        </div>
        {t.login?.enabled ? <span className="pill ok">Sign-in on</span>
          : <button className="btn btn-primary btn-sm" onClick={() => setDlg("login")}><Icon name="key" />Create my sign-in</button>}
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
            return out.asked.length ? [`Asked ${out.asked.map(firstName).join(", ")}.`, "ok"] : [`Nobody was asked. ${out.skipped.join("; ")}`, "warn"];
          })}><Icon name="send" />Ask now</button>
        <button className="btn btn-ghost btn-sm" onClick={() => setDlg("loop")}><Icon name="sliders" />Times and messages</button>
      </div>

      <div className="card">
        <h3>Who is free when · {dayLabel(t.day, true)}<span className="sp" />
          <span className="legend"><span><i className="f" />Free (they said so)</span><span><i className="m" />In a meeting</span><span><i className="g" />Usual pattern, not confirmed</span></span></h3>
        {t.team.length === 0 ? (
          <p className="meta">No team members yet. Create one with a role, send them their Telegram link, then add them to a board.</p>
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
        <div className="col2">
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
            and sends the link to each person in their chat.</p>
          </div>
          <div className="card grp">
            <h3><Icon name="team" size={15} />Groups<span className="sp" />
              <label className="keep">Keep what is said for
                <select className="select sm" value={t.group_memory_days} aria-label="Keep group messages for"
                  onChange={(e) => act(() => api.saveGroupMemory(Number(e.target.value)), "Saved.")}>
                  {[[0, "not at all"], [3, "3 days"], [7, "7 days"], [14, "14 days"], [30, "30 days"]].map(([d, l]) => <option key={d} value={d}>{l}</option>)}
                </select></label></h3>
            {t.groups.length === 0 ? (
              <p className="meta">Donna isn't in a group yet. Add {t.telegram.username ? `@${t.telegram.username}` : "her Telegram bot"} to a Telegram
                group yourself (or let an Admin do it); if anyone else adds her, she leaves. To hear “@{t.telegram.username || "donna"} …” in a group,
                switch off the bot's group privacy in @BotFather (/setprivacy) or make her a group admin.</p>
            ) : t.groups.map((g) => (
              <div key={g.chat_id} className="mem grow-row">
                <Avatar name={g.title} size={32} />
                <div className="grow"><b>{g.title}</b>
                  <small>{g.added_by_name ? `added by ${firstName(g.added_by_name)}` : "Telegram group"}
                    {g.last_message_at ? ` · last message ${new Date(g.last_message_at * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}` : ""}</small>
                </div>
                <select className="select sm gsel" value={g.board_id} aria-label={`Client board for ${g.title}`}
                  onChange={(e) => act(() => api.updateGroup(g, { board_id: e.target.value }), "Saved.")}>
                  <option value="">Team group (every board)</option>
                  {t.board_options.map((b) => <option key={b.id} value={b.id}>Only {b.name}</option>)}
                </select>
                <Switch checked={g.enabled} label={`Donna answers in ${g.title}`} onChange={(on) => act(() => api.updateGroup(g, { enabled: on }))} />
                <button className="btn btn-ghost btn-sm" disabled={busy}
                  onClick={() => window.confirm(`Take Donna out of “${g.title}” and forget what was said there?`) && act(() => api.removeGroup(g), "Donna left the group.")}>Remove</button>
              </div>
            ))}
            {t.groups.length > 0 && <p className="meta gnote">She answers there only when someone on your team mentions her or replies to her, by that person's
              role. A group set to one client only knows that board. The price and your private notes are never written in a group.</p>}
          </div>
        </div>
        <div className="card">
          <h3>Members<span className="sp" /><span className="meta">{t.team.length}</span></h3>
          {t.team.map((m) => (
            <div key={m.contact_id} className="mem">
              <Avatar name={m.name} size={36} />
              <div className="grow"><b>{m.name}</b><span className={`rolep r-${m.role}`}>{m.role_label}</span>{m.title && <span className="meta"> · {m.title}</span>}
                <small>{m.boards.length ? `on ${m.boards.length} board${m.boards.length === 1 ? "" : "s"}` : "on no board yet"} · {jobText(m)} · {m.channels.length
                  ? `${m.used_today} of ${m.limit} answers today` : "not joined yet"}{m.web?.active ? " · signs in on the web" : ""}</small>
                {m.channels.length === 0 ? <small className="warn">{m.invite_expires ? "Their link hasn't been opened yet." : "Send them their Telegram link (Edit → Invite link)."}</small>
                  : !m.reachable && <small className="warn">Donna can't message them: they are paused or switched off in Contacts.</small>}
                {!m.email && <small className="warn">No email, so no calendar invite.</small>}
              </div>
              <button className="btn btn-ghost btn-sm" onClick={() => setDlg(m)}>Edit</button>
            </div>
          ))}
          <div className="foot"><button className="btn btn-secondary btn-sm" onClick={() => setDlg("new")}><Icon name="useradd" />Create a team member</button>
            <span className="meta">Then add them to a board from the board's People tab.</span></div>
        </div>
      </div>

      {dlg === "new" && <MemberDialog t={t} candidates={t.candidates} onClose={() => { setDlg(null); load(); }} onSaved={() => { setDlg(null); load(); }} />}
      {dlg && typeof dlg === "object" && <MemberDialog t={t} member={dlg} candidates={[]} onClose={() => { setDlg(null); load(); }} onSaved={() => { setDlg(null); load(); }} />}
      {dlg === "roles" && <RolesDialog t={t} onClose={() => { setDlg(null); load(); }} />}
      {dlg === "telegram" && <TelegramDialog t={t} onClose={() => { setDlg(null); load(); }} />}
      {dlg === "loop" && <LoopDialog t={t} onClose={() => { setDlg(null); load(); }} />}
      {dlg === "login" && <OwnLoginDialog name={me?.name || t.owner_name || ""} onClose={() => setDlg(null)} onDone={() => window.location.reload()} />}
    </div>
  );
}

/* ------------------------------------------------------------------ the Team page of a signed-in teammate */
function OwnTeam({ t, onDay, onBoards, onSave }: { t: TeamOverview; onDay: (day: string) => void; onBoards: () => void; onSave: (text: string) => Promise<void> }) {
  const me = t.me!;
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const isTomorrow = t.day === addDays(t.today, 1);
  const shown = t.team.filter((r) => r.shown);
  const common = together(shown);
  return (
    <div className="page boards team">
      <div className="phead">
        <div>
          <h1>Team</h1>
          <p>You are a <b>{me.role_label}</b>: you can {me.can}. Donna has answered you {me.used_today} of {me.limit} times today.</p>
        </div>
        <div className="quick">
          <div className="seg" role="radiogroup" aria-label="Day">
            <button role="radio" aria-checked={t.day === t.today} className={t.day === t.today ? "on" : ""} onClick={() => onDay(t.today)}>Today</button>
            <button role="radio" aria-checked={isTomorrow} className={isTomorrow ? "on" : ""} onClick={() => onDay(addDays(t.today, 1))}>Tomorrow</button>
          </div>
        </div>
      </div>

      <div className="card">
        <h3>Who is free when · {dayLabel(t.day, true)}<span className="sp" />
          <span className="legend"><span><i className="f" />Free (they said so)</span><span><i className="m" />In a meeting</span><span><i className="g" />Usual pattern, not confirmed</span></span></h3>
        <div className="avgrid">
          <div className="avrow head"><span /><HourScale span={t.window} /><span /></div>
          {shown.map((r) => {
            const busy = t.meetings.filter((m) => m.start && m.status !== "cancelled" && m.attendees.some((a) => a.contact_id === r.contact_id))
              .map((m): [number, number] => [toMin(m.start), toMin(m.start) + m.minutes]);
            return (
              <div key={r.contact_id} className="avrow">
                <span className="bwho"><Avatar name={r.name} size={26} /><span>{r.me ? "You" : r.name}<small>{r.answered ? `said: ${r.raw || r.text}` : r.me ? "you haven't said yet" : "no answer yet"}</small></span></span>
                <FreeBar span={t.window} free={r.slots} guess={r.guess} busy={busy} />
                {r.me && editing ? (
                  <form className="avedit" onSubmit={(e) => { e.preventDefault(); if (text.trim()) onSave(text).then(() => setEditing(false)); }}>
                    <input className="input" autoFocus value={text} placeholder="7 – 9 pm, or not free" aria-label="Your free time"
                      onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Escape" && setEditing(false)} />
                    <button className="btn btn-primary btn-sm" disabled={!text.trim()}>Save</button>
                  </form>
                ) : r.me ? (
                  <button className={`pill ${r.answered ? "ok" : "warn"} pill-btn`} title="Say when you are free" onClick={() => { setText(""); setEditing(true); }}>
                    {r.answered ? r.text : "Say when you're free"}<Icon name="pen" size={11} /></button>
                ) : <span className={`pill ${r.answered ? "ok" : "off"}`}>{r.answered ? r.text : "Not answered"}</span>}
              </div>
            );
          })}
        </div>
        {shown.length > 1 && shown.some((r) => r.answered) && (
          <p className="common">{common.length ? <>Free together: <b>{common.map(([a, b]) => `${clock(a)} – ${clock(b)}`).join(", ")}</b></> : "No time in common from the answers so far."}</p>
        )}
        {shown.length < t.team.length && <p className="foot">{me.free === "boards" ? "Your role shows the free time of the people on your boards." : "Your role shows only your own free time."}</p>}
      </div>

      <div className="two-cards">
        <div className="card">
          <h3><Icon name="cal" size={15} />Meetings for {dayLabel(t.day)}</h3>
          {t.meetings.length === 0 ? <p className="meta">Nothing planned on your boards. Ask for one from a <button className="linkbtn" onClick={onBoards}>client board</button>, or ask Donna in chat.</p>
            : t.meetings.map((m) => <MeetingRow key={m.id} m={m} showBoard showDay={false} onChanged={() => {}} readOnly />)}
        </div>
        <div className="card">
          <h3>Members<span className="sp" /><span className="meta">{t.team.length}</span></h3>
          {t.team.map((m) => (
            <div key={m.contact_id} className="mem">
              <Avatar name={m.name} size={36} />
              <div className="grow"><b>{m.name}{m.me ? " (you)" : ""}</b><span className={`rolep r-${m.role}`}>{m.role_label}</span>
                <small>{m.title || "On the team"}</small></div>
            </div>
          ))}
        </div>
      </div>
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
function MemberDialog({ t, member, candidates, onClose, onSaved }: {
  t: TeamOverview; member?: TeamDay; candidates: { id: string; name: string }[]; onClose: () => void; onSaved: () => void;
}) {
  const toast = useToast();
  const jh = member?.job_hours ?? {};
  const [from, setFrom] = useState<"new" | "contact">("new");
  const [f, setF] = useState({
    contact_id: candidates[0]?.id ?? "", name: member?.name ?? "", phone: "", email: member?.email ?? "", title: member?.title ?? "",
    job: Boolean(jh.start), days: jh.days ?? [0, 1, 2, 3, 4], start: jh.start ?? "10:00", end: jh.end ?? "19:00", checkin: member?.checkin ?? true,
    role: member?.role ?? "member",
  });
  const [sw, setSw] = useState<RoleRights>(member?.switches ?? {});
  const [invite, setInvite] = useState<InviteLink | null>(null);
  const [made, setMade] = useState<TeamMember | null>(null);   // just created: the dialog stays to show their link
  const role = t.roles.find((r) => r.id === f.role);
  const makeLink = async (cid: string) => {
    try { setInvite(await api.inviteMember(cid)); } catch (e) { setErr((e as Error).message); }
  };
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const job_hours = f.job ? { days: f.days, start: f.start, end: f.end } : {};
  const save = async () => {
    setSaving(true);
    setErr(null);
    try {
      if (member) {
        await api.updateMember(member.contact_id, { name: f.name, email: f.email, title: f.title, job_hours, checkin: f.checkin, role: f.role, switches: sw });
        toast("Saved.");
        return onSaved();
      }
      const m = from === "contact"
        ? await api.createMember({ contact_id: f.contact_id, email: f.email, title: f.title, job_hours, checkin: f.checkin, role: f.role })
        : await api.createMember({ name: f.name, phone: f.phone, email: f.email, title: f.title, job_hours, checkin: f.checkin, role: f.role });
      toast("Team member created. Add them to a board from the board's People tab.");
      if (!t.telegram.connected || m.channels.includes("telegram")) return onSaved();
      setMade(m);          // show their Telegram link right away
      setSaving(false);
      await makeLink(m.contact_id);
    } catch (e) { setErr((e as Error).message); setSaving(false); }
  };
  const remove = async () => {
    try { await api.removeMember(member!.contact_id); toast(`${member!.name} is no longer on the team. They stay in Contacts.`); onSaved(); }
    catch (e) { setErr((e as Error).message); }
  };
  const valid = member ? f.name.trim() : from === "contact" ? f.contact_id : f.name.trim();
  if (made) return (
    <Dialog open onClose={onClose} labelledBy="tm-title" className="task-dlg">
      <div className="dlg">
        <DialogHead id="tm-title" eyebrow="Team" title={`${made.name} is on the team`} onClose={onClose} />
        <div className="dlg-body">
          {invite ? <LinkBox invite={invite} name={firstName(made.name)} /> : err ? <Result kind="err">{err}</Result> : <span className="meta">Making their link…</span>}
        </div>
        <div className="dlg-foot"><span className="grow" /><button className="btn btn-primary" onClick={onClose}>Done</button></div>
      </div>
    </Dialog>
  );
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
                : <div className="field"><label htmlFor="tm-p">WhatsApp number (optional)</label>
                  <input className="input mono" id="tm-p" value={f.phone} placeholder="only if they also use WhatsApp" onChange={(e) => setF({ ...f, phone: e.target.value })} /></div>}
            </div>
          )}
          <div className="field"><label htmlFor="tm-r">Role</label>
            <div className="seg roleseg" role="radiogroup" id="tm-r" aria-label="Role">
              {t.roles.map((r) => (
                <button key={r.id} type="button" role="radio" aria-checked={f.role === r.id} className={f.role === r.id ? "on" : ""}
                  onClick={() => setF({ ...f, role: r.id })}>{r.label}</button>
              ))}
            </div>
            <span className="help">{role?.help} {member && f.role === member.role ? `Now: can ${member.can}.` : ""}</span></div>
          {member && (
            <div className="tgbox">
              <div className="srow"><div className="grow"><b>Telegram</b>
                <span>{member.channels.includes("telegram") ? "Joined. They talk to Donna in their own chat with her."
                  : t.telegram.connected ? "Not joined yet. Make a link and send it to them; it works once, for 7 days."
                    : "Connect Donna's Telegram bot in Connections first."}</span></div>
                {member.channels.includes("telegram") ? <span className="pill ok">Joined</span>
                  : <button className="btn btn-secondary btn-sm" disabled={!t.telegram.connected} onClick={() => makeLink(member.contact_id)}>
                    <Icon name="link" />{invite || member.invite_expires ? "New link" : "Invite link"}</button>}
              </div>
              {invite && <LinkBox invite={invite} name={firstName(member.name)} />}
            </div>
          )}
          {member && <WebSignIn t={t} member={member} onError={setErr} />}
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
          {member && (
            <details className="own" open={Object.keys(sw).length > 0}>
              <summary><b>Only for {firstName(member.name)}</b><span className="meta">{Object.keys(sw).length
                ? `${Object.keys(sw).length} ${Object.keys(sw).length === 1 ? "switch differs" : "switches differ"} from the ${role?.label} role` : `same as every ${role?.label}`}</span></summary>
              {t.rights.map((spec) => (
                <div key={spec.key} className="srow ownrow">
                  <div className="grow"><b>{spec.label}</b></div>
                  {spec.kind === "number" ? (
                    <input className="input sm num" type="number" min={spec.min} max={spec.max} aria-label={spec.label} value={spec.key in sw ? Number(sw[spec.key]) : ""}
                      placeholder={`${shown(spec, t.role_rights[f.role]?.[spec.key])} (role)`}
                      onChange={(e) => setSw(e.target.value === "" ? without(sw, spec.key) : { ...sw, [spec.key]: clamp(spec, Number(e.target.value)) })} />
                  ) : (
                    <select className={`select sm ${spec.key in sw ? "chg" : ""}`} aria-label={spec.label} value={spec.key in sw ? JSON.stringify(sw[spec.key]) : ""}
                      onChange={(e) => setSw(e.target.value === "" ? without(sw, spec.key) : { ...sw, [spec.key]: JSON.parse(e.target.value) })}>
                      <option value="">As the role: {shown(spec, t.role_rights[f.role]?.[spec.key])}</option>
                      {(spec.kind === "switch" ? [[true, "Yes"], [false, "No"]] as [RightValue, string][] : Object.entries(spec.values ?? {}))
                        .map(([v, label]) => <option key={String(v)} value={JSON.stringify(v)}>{label}</option>)}
                    </select>
                  )}
                </div>
              ))}
            </details>
          )}
          {!member && <span className="help">They join on Telegram with a one-time link you get after creating them. Donna can message a team
            member first (check-ins, briefs, reminders).</span>}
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

/** A teammate's sign-in for the web app, in their profile: the email they sign in with, a one-time link, and taking it away. */
function WebSignIn({ t, member, onError }: { t: TeamOverview; member: TeamDay; onError: (e: string | null) => void }) {
  const toast = useToast();
  const [web, setWeb] = useState<WebAccess | undefined>(member.web);
  const [email, setEmail] = useState(member.web?.email || member.email || "");
  const [link, setLink] = useState<{ link: string; expires_at: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const on = !!t.login?.enabled, first = firstName(member.name);
  const run = async (fn: () => Promise<void>) => {
    setBusy(true); onError(null);
    try { await fn(); } catch (e) { onError((e as Error).message); }
    setBusy(false);
  };
  const make = () => run(async () => { const r = await api.webInvite(member.contact_id, email.trim()); setLink({ link: r.link, expires_at: r.expires_at }); setWeb(r.web); });
  const remove = () => window.confirm(`Take ${first}'s web sign-in away? They are signed out, and the accounts they connected there are forgotten.`)
    && run(async () => { await api.webRemove(member.contact_id); setWeb(undefined); setLink(null); toast(`${first} can no longer sign in on the web.`); });
  const copy = async () => {
    try { await navigator.clipboard.writeText(link!.link); toast("Link copied."); } catch { toast("Select the link and copy it.", "warn"); }
  };
  return (
    <div className="tgbox">
      <div className="srow"><div className="grow"><b>Web app</b>
        <span>{!on ? "Create your own sign-in first (Team, “The web app”). Then you can give teammates theirs."
          : web?.active ? `Signs in as ${web.email}${web.last_login_at ? `, last ${timeAgo(web.last_login_at)}` : ""}. A new link lets them choose a new password.`
          : web?.email ? "Invited, but they haven't chosen a password yet. A new link cancels the old one."
          : "No sign-in yet. Make a link and send it to them; they choose their own password. It works once, for 7 days."}</span></div>
        {web?.active && <span className="pill ok">Can sign in</span>}
      </div>
      {on && (
        <div className="lrow">
          <input className="input" type="email" value={email} placeholder="their email" aria-label={`${first}'s sign-in email`} onChange={(e) => setEmail(e.target.value)} />
          <button className="btn btn-secondary btn-sm" disabled={busy || !email.trim()} onClick={make}><Icon name="link" />{web?.email ? "New link" : "Sign-in link"}</button>
          {web?.email && <button className="btn btn-ghost btn-sm" disabled={busy} onClick={remove}>Remove</button>}
        </div>
      )}
      {link && (
        <div className="linkbox">
          <div className="lrow">
            <input className="input mono" readOnly value={link.link} aria-label="Sign-in link" onFocus={(e) => e.target.select()} />
            <button className="btn btn-primary btn-sm" onClick={copy}><Icon name="copy" />Copy</button>
          </div>
          <span className="help">Send this to {first} yourself. They open it, choose a password, and are in as a {member.role_label}. It works once,
            until {new Date(link.expires_at * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" })}.</span>
        </div>
      )}
    </div>
  );
}

const without = (o: RoleRights, key: string) => Object.fromEntries(Object.entries(o).filter(([k]) => k !== key));
const clamp = (spec: RightSpec, n: number) => Math.max(spec.min ?? 0, Math.min(spec.max ?? 1000, Math.round(n || 0)));

/** A one-time link with Copy, and what to do with it. */
function LinkBox({ invite, name, own }: { invite: InviteLink; name: string; own?: boolean }) {
  const toast = useToast();
  const copy = async () => {
    try { await navigator.clipboard.writeText(invite.link); toast("Link copied."); }
    catch { toast("Select the link and copy it.", "warn"); }
  };
  return (
    <div className="linkbox">
      <div className="lrow">
        <input className="input mono" readOnly value={invite.link} aria-label="Invite link" onFocus={(e) => e.target.select()} />
        <button className="btn btn-primary btn-sm" onClick={copy}><Icon name="copy" />Copy</button>
      </div>
      <span className="help">{own
        ? <>Open this on the phone where your Telegram is and tap <b>Start</b>. That Telegram account becomes the super admin's.</>
        : <>Send this to {name} yourself. Opening it in Telegram and tapping <b>Start</b> connects that Telegram account to Donna as {name}.</>}
        {" "}It works once, until {new Date(invite.expires_at * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" })}; a
        new link cancels this one.</span>
    </div>
  );
}

/* ------------------------------------------------------------------ roles and rights: the table you edit */
function RolesDialog({ t, onClose }: { t: TeamOverview; onClose: () => void }) {
  const toast = useToast();
  const [table, setTable] = useState(t.role_rights);
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const set = (role: string, key: string, v: RightValue) => setTable({ ...table, [role]: { ...table[role], [key]: v } });
  const changed = t.roles.some((r) => t.rights.some((s) => table[r.id][s.key] !== t.role_defaults[r.id][s.key]));
  const dirty = JSON.stringify(table) !== JSON.stringify(t.role_rights);
  const save = async () => {
    setSaving(true);
    setErr(null);
    try { await api.saveRoles(table); toast("Saved. It applies from everyone's next message."); onClose(); }
    catch (e) { setErr((e as Error).message); setSaving(false); }
  };
  const groups = [...new Set(t.rights.map((s) => s.group))];
  const people = (role: string) => t.team.filter((m) => m.role === role).length;
  return (
    <Dialog open onClose={onClose} labelledBy="rr-title" className="roles-dlg">
      <div className="dlg">
        <DialogHead id="rr-title" eyebrow="Team" title="Roles and rights" onClose={onClose} />
        <div className="dlg-body">
          <p>What each role may do with Donna. You are the super admin: everything, without limits, and only you change this table. One
            person can differ from their role in their own profile. On a board, its board admin has the Admin column and its team lead the
            Lead column, for that board only.</p>
          <div className="rr-wrap">
            <div className="rr" role="table" aria-label="Rights by role">
              <div className="rr-row rr-head" role="row">
                <span role="columnheader" />
                <span role="columnheader" className="you"><b>Super admin</b><small>you</small></span>
                {t.roles.map((r) => <span key={r.id} role="columnheader" title={r.help}><b>{r.label}</b><small>{people(r.id)} {people(r.id) === 1 ? "person" : "people"}</small></span>)}
              </div>
              {groups.map((g) => (
                <div key={g} role="rowgroup">
                  <div className="rr-group">{g}</div>
                  {t.rights.filter((s) => s.group === g).map((spec) => (
                    <div key={spec.key} className="rr-row" role="row">
                      <span role="rowheader"><b>{spec.label}</b>{spec.help && <small>{spec.help}</small>}</span>
                      <span role="cell" className="you">{spec.kind === "number" ? "No limit" : <Icon name="check" size={14} />}</span>
                      {t.roles.map((r) => {
                        const v = table[r.id][spec.key], label = `${spec.label}, ${r.label}`;
                        return (
                          <span key={r.id} role="cell" className={v !== t.role_defaults[r.id][spec.key] ? "chg" : ""}>
                            {spec.kind === "switch" ? <Switch checked={Boolean(v)} label={label} onChange={(on) => set(r.id, spec.key, on)} />
                              : spec.kind === "choice" ? (
                                <select className="select sm" aria-label={label} value={String(v)} onChange={(e) => set(r.id, spec.key, e.target.value)}>
                                  {Object.entries(spec.values ?? {}).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
                              ) : <input className="input sm num" type="number" min={spec.min} max={spec.max} aria-label={label} value={Number(v)}
                                onChange={(e) => set(r.id, spec.key, clamp(spec, Number(e.target.value)))} />}
                          </span>
                        );
                      })}
                    </div>
                  ))}
                </div>
              ))}
              <div role="rowgroup">
                <div className="rr-group">Only you</div>
                {t.super_only.map((line) => (
                  <div key={line} className="rr-row locked" role="row">
                    <span role="rowheader"><b>{line}</b></span>
                    <span role="cell" className="you"><Icon name="check" size={14} /></span>
                    {t.roles.map((r) => <span key={r.id} role="cell" className="no">–</span>)}
                  </div>
                ))}
              </div>
            </div>
          </div>
          {err && <Result kind="err">{err}</Result>}
        </div>
        <div className="dlg-foot">
          {changed ? <button className="btn btn-ghost btn-sm" onClick={() => setTable(t.role_defaults)}>Back to Donna's defaults</button>
            : <span className="meta">These are Donna's defaults.</span>}
          <span className="grow" />
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={!dirty || saving} onClick={save}>Save</button>
        </div>
      </div>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ Donna on Telegram: her name for the team, and your own link */
function TelegramDialog({ t, onClose }: { t: TeamOverview; onClose: () => void }) {
  const toast = useToast();
  const [name, setName] = useState(t.workspace_name);
  const [line, setLine] = useState(t.agent_line);
  const [invite, setInvite] = useState<InviteLink | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const saveName = async () => {
    try { setLine((await api.saveWorkspace(name)).agent_line); toast("Saved."); } catch (e) { setErr((e as Error).message); }
  };
  return (
    <Dialog open onClose={onClose} labelledBy="tg-title" className="task-dlg">
      <div className="dlg">
        <DialogHead id="tg-title" eyebrow="Team" title="Donna on Telegram" onClose={onClose} />
        <div className="dlg-body">
          <div className="field"><label htmlFor="tg-ws">Your company or team</label>
            <div className="lrow">
              <input className="input" id="tg-ws" value={name} maxLength={60} placeholder="leave empty for “your team”" onChange={(e) => setName(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && saveName()} />
              <button className="btn btn-secondary btn-sm" disabled={name.trim() === t.workspace_name && line === t.agent_line} onClick={saveName}>Save</button>
            </div>
            <span className="help">To a teammate she says: “I'm Donna, {line}.” To everyone else: “an AI agent working with you”, by your name.</span></div>
          <div className="tgbox">
            <div className="srow"><div className="grow"><b>Your own Telegram</b>
              <span>{t.telegram.owner_linked ? "Linked. That chat is yours: every tool, no limits. A new link moves it to another account."
                : t.telegram.connected ? "Open your link on the phone with your Telegram and tap Start. That chat becomes the super admin's."
                  : "Connect Donna's Telegram bot in Connections first."}</span></div>
              <button className="btn btn-secondary btn-sm" disabled={!t.telegram.connected}
                onClick={async () => { try { setInvite(await api.ownerLink()); } catch (e) { setErr((e as Error).message); } }}>
                <Icon name="link" />{t.telegram.owner_linked || invite ? "New link" : "Get my link"}</button>
            </div>
            {invite && <LinkBox invite={invite} name="you" own />}
          </div>
          {err && <Result kind="err">{err}</Result>}
        </div>
        <div className="dlg-foot"><span className="grow" /><button className="btn btn-primary" onClick={onClose}>Done</button></div>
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
          <div className="srow"><div className="grow"><b>Teammates may book meetings at once</b>
            <span>Off: every meeting a teammate asks for waits for your OK, whatever “Meetings” says in Roles and rights.</span></div>
            <Switch checked={s.board_admins_book} label="Teammates may book meetings at once" onChange={(v) => setS({ ...s, board_admins_book: v })} /></div>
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
