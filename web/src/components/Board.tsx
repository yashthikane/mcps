/* One client board, as a bento (the owner's sketch; docs/design/donna-client-board-bento.html): cover and team on
   top, four number tiles, then the sections as colour-folder tabs. Overview holds the board's tasks (to-dos with a
   person and a due date, and scheduled tasks Donna runs), the latest updates, "Create task" and the members' schedule.
   The rules live in donna/boards.py and donna/tasks.py; this only shows and edits. */
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type RefObject } from "react";
import { api, type BoardFull, type BoardMeeting, type BoardPerson, type BoardSuggestion, type BoardTaskRun, type ScheduledTask, type Slot,
  type TaskInput, type TeamDay, type TeamOverview } from "../api";
import { Icon } from "../icons";
import { COVERS, PICTURE_SETS } from "./boardArt";
import { addDays, Avatar, BoardIcon, clock, Cover, dayLabel, firstName, FreeBar, meetingSpan, MeetingRow, ScheduleMeet, together, toMin } from "./boardKit";
import { tileColour } from "./Contacts";
import { describeRule, fmtWhen } from "./Tasks";
import { Dialog, DialogHead, Result, Switch, useToast } from "./ui";

type Tab = "overview" | "client" | "calendar" | "progress" | "people" | "notes";
type Act = (fn: () => Promise<unknown>, done?: string) => Promise<void>;
type Seed = { day?: string; title?: string; start?: string };
type Sched = { tasks: ScheduledTask[]; runs: BoardTaskRun[]; error?: string };
/** Someone a task can be for: you, or a team member on this board. */
interface Who { key: string; name: string; short: string; colour: string; role: string; admin: boolean; person?: BoardPerson }

const OWNER = "owner";
const SECTIONS: [Tab, string, string, string][] = [["overview", "Overview", "board", "#A855F7"], ["client", "Client", "doc", "#FB923C"], ["calendar", "Calendar", "cal", "#22D3EE"],
  ["progress", "Progress", "flag", "#FBBF24"], ["people", "People", "users", "#F472B6"], ["notes", "Notes", "notes", "#34D399"]];
const ROLE_SHORT: Record<string, string> = { admin: "Admin", lead: "Lead", poc: "Contact", member: "Member" };
const ENTRY_LABEL = { update: "Update", meeting: "Meeting", decision: "Decision", stage: "Stage", note: "Note" } as const;
const ENTRY_ICON = { update: "pen", meeting: "video", decision: "flag", stage: "arrow", note: "note" } as const;
const SOURCE = { web: "on the web", whatsapp: "on WhatsApp", donna: "", notes: "· meeting notes" } as const;
const IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"];
const LIVE = ["scheduled", "running", "paused", "failed"];

const tint = (c: string) => ({ "--c": c }) as CSSProperties;
const stamp = (at: number) => new Date(at * 1000).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true });
const hhmm = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const nowMin = () => { const d = new Date(); return d.getHours() * 60 + d.getMinutes(); };
const dueText = (due: string, today: string) => !due ? "No date" : due === today ? "Today" : due === addDays(today, 1) ? "Tomorrow" : dayLabel(due);
/** The Sunday that ends the week `day` is in. */
const weekEnd = (day: string) => addDays(day, (7 - new Date(`${day}T12:00:00Z`).getUTCDay()) % 7);

/** Where a team member stands right now, from what they answered for today. */
function freeNow(row: TeamDay | undefined): [string, string] {
  if (!row) return ["none", "Not asked today"];
  if (!row.answered) return ["none", row.asked ? "Asked, no answer" : "Not asked today"];
  const now = nowMin(), next = row.slots.find(([, e]) => e > now);
  return !next ? ["busy", "Not free today"] : next[0] <= now ? ["free", "Free now"] : ["later", `Free ${clock(next[0])}`];
}

function Face({ w, size }: { w: { name: string; colour: string; admin?: boolean }; size: number }) {
  return (
    <span className="bb-face" style={tint(w.colour)}>
      <Avatar name={w.name} size={size} />
      {w.admin && <i className="bb-crown" title="Runs this board"><Icon name="shield" size={10} /></i>}
    </span>
  );
}

/* ------------------------------------------------------------------ the page */
export default function BoardPage({ id, onBack, onTeam, onTasks }: { id: string; onBack: () => void; onTeam: () => void; onTasks: (boardId: string) => void }) {
  const toast = useToast();
  const [b, setB] = useState<BoardFull | null>(null);
  const [sched, setSched] = useState<Sched | null>(null);
  const [days, setDays] = useState<Record<string, TeamOverview>>({});
  const load = useCallback(async () => {
    try { setB(await api.board(id)); } catch (e) { toast((e as Error).message, "err"); onBack(); }
  }, [id, toast, onBack]);
  const loadSched = useCallback(async () => {
    try {
      const [tasks, runs] = await Promise.all([api.tasks(id), api.boardTaskRuns(id)]);
      setSched({ tasks, runs });
    } catch (e) { setSched((s) => ({ tasks: s?.tasks ?? [], runs: s?.runs ?? [], error: (e as Error).message })); }
  }, [id]);
  const loadDay = useCallback(async (day: string) => {
    try { const t = await api.team(day); setDays((d) => ({ ...d, [day]: t })); } catch { /* the schedule tile shows "Loading…" */ }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    loadSched();
    const timer = setInterval(() => { if (!document.hidden) loadSched(); }, 30000);
    return () => clearInterval(timer);
  }, [loadSched]);
  useEffect(() => { if (b) loadDay(b.today); }, [b, loadDay]);
  const act = useCallback<Act>(async (fn, done) => {
    try { await fn(); if (done) toast(done); await load(); } catch (e) { toast((e as Error).message, "err"); }
  }, [load, toast]);

  if (!b) return <div className="page boards bb"><span className="meta">Loading…</span></div>;
  return <Bento b={b} sched={sched} days={days} act={act} load={load} loadSched={loadSched} loadDay={loadDay} onBack={onBack} onTeam={onTeam} onTasks={onTasks} />;
}

function Bento({ b, sched, days, act, load, loadSched, loadDay, onBack, onTeam, onTasks }: {
  b: BoardFull; sched: Sched | null; days: Record<string, TeamOverview>; act: Act; load: () => Promise<void>; loadSched: () => Promise<void>;
  loadDay: (day: string) => Promise<void>; onBack: () => void; onTeam: () => void; onTasks: (boardId: string) => void;
}) {
  const [tab, setTab] = useState<Tab>("overview");
  const [dlg, setDlg] = useState<null | "meet" | "add" | "cover" | "pic">(null);
  const [profile, setProfile] = useState<string | null>(null);   // "owner", a contact id, or "c<board person id>"
  const [seed, setSeed] = useState<Seed>({});
  const [confirmDelete, setConfirmDelete] = useState(false);
  const openMeet = (s: Seed = {}) => { setSeed(s); setDlg("meet"); };

  const team = b.people.filter((p) => p.kind === "team"), clients = b.people.filter((p) => p.kind === "client");
  const whos = useMemo<Who[]>(() => [
    { key: OWNER, name: "You", short: "You", colour: tileColour("You"), role: "Owner", admin: true },
    ...b.people.filter((p) => p.kind === "team").map((p) => ({ key: p.contact_id!, name: p.name, short: firstName(p.name), colour: tileColour(p.name),
      role: ROLE_SHORT[p.role] ?? p.role_label, admin: p.role === "admin", person: p })),
  ], [b.people]);
  const today = days[b.today]?.team ?? [];
  const rowOf = (key: string) => today.find((r) => r.contact_id === key);
  const upcoming = b.meetings.filter((m) => (m.status === "suggested" || m.status === "booked") && m.day >= b.today);
  const notes = b.entries.filter((e) => e.kind === "meeting");
  const live = (sched?.tasks ?? []).filter((t) => LIVE.includes(t.status));
  const counts: Record<Tab, number> = { overview: 0, client: 0, calendar: upcoming.length, progress: b.entries.length, people: b.people.length + 1, notes: notes.length };
  const shownClient = profile?.startsWith("c") ? clients.find((c) => `c${c.id}` === profile) : undefined;
  const shownWho = whos.find((w) => w.key === profile);

  return (
    <div className="page boards bb">
      <div className="bb-grid">
        <Cover cover={b.cover} className="bb-hero">
          <div className="bb-shade" />
          <div className="bb-htop">
            <span className="bb-glass"><button className="bb-back" onClick={onBack}>Boards</button><Icon name="chevron" size={12} /><b>{b.name}</b></span>
            <span className="sp" />
            <span className="bb-chip"><i />{b.stage}</span>
            <button className="bb-glass" onClick={() => setDlg("cover")}><Icon name="image" size={14} />Change cover</button>
            {confirmDelete ? (<>
              <button className="bb-glass danger" onClick={() => act(async () => { await api.deleteBoard(b.id); onBack(); })}>Delete board and its history</button>
              <button className="bb-glass" onClick={() => setConfirmDelete(false)}>Keep</button>
            </>) : <button className="bb-glass ico" aria-label="Delete this board" title="Delete this board" onClick={() => setConfirmDelete(true)}><Icon name="trash" size={14} /></button>}
          </div>
          <div className="bb-hbot">
            <button className="bb-pp" onClick={() => setDlg("pic")} aria-label="Change the profile picture"><BoardIcon name={b.name} icon={b.icon} size={74} /></button>
            <div className="bb-names">
              <input className="bb-title" key={`n${b.name}`} defaultValue={b.name} aria-label="Board name"
                onBlur={(e) => e.target.value.trim() && e.target.value.trim() !== b.name && act(() => api.updateBoard(b.id, { name: e.target.value }))} />
              <input className="bb-tagline" key={`t${b.tagline}`} defaultValue={b.tagline} placeholder="Add one line about this client" aria-label="Tagline"
                onBlur={(e) => e.target.value.trim() !== b.tagline && act(() => api.updateBoard(b.id, { tagline: e.target.value }))} />
            </div>
          </div>
        </Cover>

        <section className="bb-t bb-s3 bb-team">
          <div className="bb-th"><span className="bb-lbl">Team · {whos.length}</span><span className="sp" />
            <button className="btn btn-secondary btn-sm btn-icon" aria-label="Add a team member" title="Add a team member" onClick={() => setDlg("add")}><Icon name="plus" size={14} /></button></div>
          <div className="bb-mcards">
            {whos.map((w) => {
              const [st, txt] = w.key === OWNER ? ["own", "Your board"] : freeNow(rowOf(w.key));
              return (
                <button key={w.key} className="bb-mc" style={tint(w.colour)} onClick={() => setProfile(w.key)} aria-label={`${w.name}, ${w.role}`}>
                  <Face w={w} size={40} /><b>{w.short}</b><span className="bb-role">{w.role}</span>
                  <span className="bb-mm"><i className={`bb-dot ${st}`} />{txt}</span>
                </button>
              );
            })}
          </div>
          {clients[0] ? (
            <button className="bb-mc wide" style={tint(tileColour(clients[0].name))} onClick={() => setProfile(`c${clients[0].id}`)}>
              <Face w={{ name: clients[0].name, colour: tileColour(clients[0].name) }} size={32} />
              <span className="bb-cw"><b>{clients[0].name}</b><span className="bb-mm">{clients[0].role_label}{clients.length > 1 ? ` · +${clients.length - 1} more` : ""}</span></span>
              <span className="bb-role">Client</span>
            </button>
          ) : <button className="bb-mc wide ghost" onClick={() => setTab("people")}><Icon name="useradd" size={16} /><span className="bb-cw"><b>Add the client's people</b><span className="bb-mm">They get email invites only</span></span></button>}
        </section>
      </div>

      <Numbers b={b} whos={whos} upcoming={upcoming} clients={clients} act={act} onMeet={openMeet} onTab={setTab} />

      <div className="bb-book" style={{ "--acc": SECTIONS.find((s) => s[0] === tab)![3] } as CSSProperties}>
        <nav className="bb-tabs" role="tablist" aria-label="Board sections">
          {SECTIONS.map(([t, label, icon, colour], i) => (
            <button key={t} role="tab" aria-selected={tab === t} className={`bb-tab ${tab === t ? "on" : ""}`}
              style={{ "--c": colour, zIndex: tab === t ? 20 : 10 - i } as CSSProperties} onClick={() => setTab(t)}>
              <Icon name={icon} size={15} /><span>{label}</span>{counts[t] > 0 && <span className="bb-cnt">{counts[t]}</span>}
            </button>
          ))}
        </nav>
        <div className="bb-page" role="tabpanel">
          <div className="bb-grid">
            {tab === "overview" && <Overview b={b} whos={whos} team={team} sched={sched} live={live} days={days} act={act} loadSched={loadSched} loadDay={loadDay}
              onMeet={openMeet} onTab={setTab} onTasks={onTasks} onAdd={() => setDlg("add")} />}
            {tab === "client" && <ClientBrief b={b} clients={clients} act={act} onTab={setTab} onProfile={setProfile} />}
            {tab === "calendar" && <Calendar b={b} upcoming={upcoming} load={load} onMeet={openMeet} />}
            {tab === "progress" && <Progress b={b} act={act} />}
            {tab === "people" && <People b={b} whos={whos} clients={clients} rowOf={rowOf} act={act} onAdd={() => setDlg("add")} onProfile={setProfile} />}
            {tab === "notes" && <Notes b={b} act={act} />}
          </div>
        </div>
      </div>

      {dlg === "meet" && <ScheduleMeet board={b} today={b.today} day={seed.day} title={seed.title} start={seed.start} onClose={() => setDlg(null)} onDone={() => { setDlg(null); load(); }} />}
      {dlg === "add" && <AddMember b={b} onClose={() => setDlg(null)} onTeam={onTeam} act={act} />}
      {dlg === "cover" && <CoverSheet b={b} act={act} onClose={() => setDlg(null)} />}
      {dlg === "pic" && <PictureSheet b={b} act={act} onClose={() => setDlg(null)} />}
      {(shownClient || shownWho) && <Profile b={b} client={shownClient} who={shownClient ? undefined : shownWho} row={shownWho && rowOf(shownWho.key)} live={live}
        span={days[b.today]?.window ?? [480, 1380]} act={act} onClose={() => setProfile(null)} />}
    </div>
  );
}

/* ------------------------------------------------------------------ the four numbers */
function Numbers({ b, whos, upcoming, clients, act, onMeet, onTab }: {
  b: BoardFull; whos: Who[]; upcoming: BoardMeeting[]; clients: BoardPerson[]; act: Act; onMeet: (s?: Seed) => void; onTab: (t: Tab) => void;
}) {
  const at = b.stages.indexOf(b.stage), next = b.stages[at + 1];
  const days = Math.max(0, Math.floor((Date.now() / 1000 - (b.stage_since ?? b.created_at)) / 86400));
  const m = upcoming[0];
  const open = b.items.filter((i) => !i.done);
  const dueToday = open.filter((i) => i.due === b.today).length, late = open.filter((i) => i.due && i.due < b.today).length;
  const busy = whos.filter((w) => open.some((i) => i.assignee === w.key));
  return (
    <div className="bb-grid bb-nums">
      <section className="bb-t bb-stat">
        <span className="bb-lbl">Stage</span>
        <span className="bb-num">{b.stage} <small>{at + 1} of {b.stages.length}</small></span>
        <div className="bb-segs" style={{ gridTemplateColumns: `repeat(${b.stages.length},1fr)` }}>{b.stages.map((s, i) => <i key={s} className={i < at ? "d" : i === at ? "n" : ""} title={s} />)}</div>
        <div className="bb-frow"><span className="meta">{days} day{days === 1 ? "" : "s"} in this stage</span><span className="sp" />
          {next && <button className="btn btn-secondary btn-sm" onClick={() => act(() => api.updateBoard(b.id, { stage: next }), `Moved to ${next}.`)}>Move to {next}<Icon name="arrow" size={13} /></button>}</div>
      </section>
      <section className="bb-t bb-stat bb-s3">
        <span className="bb-lbl">Next meeting</span>
        <span className="bb-num">{m ? (m.start ? clock(toMin(m.start)) : "No time yet") : "None"}</span>
        <span className="meta bb-1l">{m ? `${m.title} · ${m.day === b.today ? "today" : dayLabel(m.day)} · ${m.minutes} min` : "Nothing is planned for this board"}</span>
        <div className="bb-frow">
          {m && <div className="bb-stack">{m.attendees.filter((a) => a.kind !== "client").map((a, i) => (
            <span key={i} className={a.contact_id && m.rsvps[a.contact_id]?.answer === "no" ? "no" : ""}
              title={a.contact_id && m.rsvps[a.contact_id]?.answer === "no" ? `${a.name} can't join` : undefined}><Avatar name={a.name} size={24} /></span>))}</div>}
          <span className="sp" />
          {!m ? <button className="btn btn-secondary btn-sm" onClick={() => onMeet()}><Icon name="video" size={14} />Schedule a Meet</button>
            : m.status === "booked" && m.meet_link ? <a className="btn btn-secondary btn-sm" href={m.meet_link} target="_blank" rel="noreferrer"><Icon name="video" size={14} />Join</a>
            : <button className="btn btn-secondary btn-sm" onClick={() => onTab("calendar")}>{m.status === "suggested" ? "Waiting for you" : "Open"}</button>}
        </div>
      </section>
      <section className="bb-t bb-stat bb-s2">
        <span className="bb-lbl">Open items</span>
        <span className="bb-num">{open.length}</span>
        <span className={`meta bb-1l ${late ? "late" : ""}`}>{late ? `${late} overdue` : dueToday ? `${dueToday} due today` : "nothing due today"}</span>
        <div className="bb-frow">{busy.length ? <div className="bb-stack">{busy.map((w) => <span key={w.key}><Avatar name={w.name} size={24} /></span>)}</div> : <span className="meta">Nobody assigned</span>}</div>
      </section>
      <section className="bb-t bb-stat bb-s3">
        <span className="bb-lbl">Proposed value</span>
        <input className="bb-num bb-value" key={`v${b.props.value ?? ""}`} defaultValue={b.props.value ?? ""} placeholder="₹ —" aria-label="Proposed value"
          onBlur={(e) => e.target.value.trim() !== (b.props.value ?? "") && act(() => api.updateBoard(b.id, { props: { ...b.props, value: e.target.value } }))} />
        <span className="meta bb-1l">quoted or agreed · click to edit</span>
        <div className="bb-frow">{clients[0] ? <><Avatar name={clients[0].name} size={22} /><span className="meta bb-1l">{clients[0].name}</span></> : <span className="meta">No client person yet</span>}</div>
      </section>
    </div>
  );
}

/* ------------------------------------------------------------------ overview */
function Overview({ b, whos, team, sched, live, days, act, loadSched, loadDay, onMeet, onTab, onTasks, onAdd }: {
  b: BoardFull; whos: Who[]; team: BoardPerson[]; sched: Sched | null; live: ScheduledTask[]; days: Record<string, TeamOverview>; act: Act;
  loadSched: () => Promise<void>; loadDay: (day: string) => Promise<void>; onMeet: (s?: Seed) => void; onTab: (t: Tab) => void;
  onTasks: (boardId: string) => void; onAdd: () => void;
}) {
  const [kind, setKind] = useState<"todo" | "sched" | "all">("todo");
  const [mode, setMode] = useState<"task" | "sched">("task");
  const input = useRef<HTMLInputElement>(null);
  const [asking, setAsking] = useState(false);
  const saved = b.suggestions.length > 0;
  const ideas: BoardSuggestion[] = saved ? b.suggestions : b.hints;
  const use = (s: BoardSuggestion) => {
    if (s.action === "meeting") onMeet({ title: s.text.replace(/^schedule (the |a )?/i, "").replace(/^./, (c) => c.toUpperCase()) });
    else if (s.action === "item") act(() => api.addBoardItem(b.id, s.text), "Added to the tasks.");
    else onTab("progress");
    if (s.id) api.setSuggestion(b.id, s.id, "done").catch(() => {});
  };
  return (<>
    <TasksTile b={b} whos={whos} sched={sched} live={live} kind={kind} setKind={setKind} act={act} loadSched={loadSched} onTasks={onTasks}
      onSchedule={() => { setMode("sched"); setTimeout(() => input.current?.focus(), 0); }} />
    <section className="bb-t">
      <div className="bb-th"><h3>Latest updates</h3><span className="sp" /><button className="btn btn-secondary btn-sm" onClick={() => onTab("progress")}>All</button></div>
      <div className="bb-ups">
        {b.entries.slice(0, 3).map((e) => (
          <div key={e.id} className="bb-up"><span className={`bb-uk ${e.kind}`}><Icon name={ENTRY_ICON[e.kind]} size={13} /></span>
            <div><p>{e.text}</p><span>{e.author || "Donna"} · {stamp(e.at)}</span></div></div>
        ))}
        {b.entries.length === 0 && <p className="meta">Nothing logged yet.</p>}
      </div>
    </section>
    <CreateTile b={b} whos={whos} mode={mode} setMode={setMode} input={input} act={act}
      onScheduled={() => { setKind("sched"); loadSched(); }} onAdded={() => kind === "sched" && setKind("todo")} />
    <ScheduleTile b={b} team={team} days={days} loadDay={loadDay} onMeet={onMeet} onAdd={onAdd} />
    <section className="bb-t bb-s6">
      <div className="bb-th"><h3>Where things stand</h3><span className="sp" /><span className="meta">what “Status” sends on WhatsApp</span></div>
      <textarea className="input textarea bb-stand" key={`s${b.summary}`} defaultValue={b.summary} aria-label="Where things stand"
        placeholder="A few lines anyone on the team can read to catch up."
        onBlur={(e) => e.target.value.trim() !== b.summary && act(() => api.updateBoard(b.id, { summary: e.target.value }), "Saved.")} />
    </section>
    <section className="bb-t bb-s6 bb-sug">
      <div className="bb-th"><h3><Icon name="bulb" size={15} />Donna suggests</h3><span className="sp" />
        <button className="btn btn-secondary btn-sm" disabled={asking} onClick={async () => { setAsking(true); await act(() => api.refreshSuggestions(b.id)); setAsking(false); }}>
          {asking ? "Thinking…" : "Refresh"}</button></div>
      {ideas.length === 0 ? <p className="meta">Nothing to suggest right now. The board is up to date.</p> : ideas.map((s, i) => (
        <div key={s.id ?? `h${i}`} className="bb-idea">
          <span className="bb-uk update"><Icon name={s.action === "meeting" ? "cal" : s.action === "item" ? "check" : "notes"} size={13} /></span>
          <div className="grow"><b>{s.text}</b><span>{s.reason}</span></div>
          <button className="btn btn-primary btn-sm" onClick={() => use(s)}>{s.action === "meeting" ? "Schedule" : s.action === "item" ? "Add task" : "Log it"}</button>
          {s.id && <button className="btn btn-ghost btn-sm btn-icon" aria-label="Dismiss" title="Dismiss" onClick={() => act(() => api.setSuggestion(b.id, s.id!, "dismissed"))}><Icon name="x" size={13} /></button>}
        </div>
      ))}
    </section>
  </>);
}

function TasksTile({ b, whos, sched, live, kind, setKind, act, loadSched, onTasks, onSchedule }: {
  b: BoardFull; whos: Who[]; sched: Sched | null; live: ScheduledTask[]; kind: "todo" | "sched" | "all"; setKind: (k: "todo" | "sched" | "all") => void;
  act: Act; loadSched: () => Promise<void>; onTasks: (boardId: string) => void; onSchedule: () => void;
}) {
  const toast = useToast();
  const [only, setOnly] = useState("all");
  const filter = whos.some((w) => w.key === only) ? only : "all";   // someone who left the board is no longer a filter
  const showT = kind !== "sched", showS = kind !== "todo";
  const open = b.items.filter((i) => !i.done), done = b.items.length - open.length;
  const forWho = (t: ScheduledTask) => t.deliver_contact_id ?? OWNER;
  const count = (key: string) => (showT ? open.filter((i) => i.assignee === key).length : 0) + (showS ? live.filter((t) => forWho(t) === key).length : 0);
  // Picking a person puts theirs on top and dims the rest, so the list never goes half empty.
  const mineFirst = <T,>(list: T[], key: (x: T) => string) => filter === "all" ? list : [...list.filter((x) => key(x) === filter), ...list.filter((x) => key(x) !== filter)];
  const dim = (key: string) => filter !== "all" && key !== filter ? " dim" : "";
  const person = (key: string) => {
    const w = whos.find((x) => x.key === key);
    return <span className="bb-asg">{w ? <><Avatar name={w.name} size={20} />{w.short}</> : <span className="meta">{key ? "Someone else" : "Nobody yet"}</span>}</span>;
  };
  const toggle = async (t: ScheduledTask) => {
    try {
      const r = await api.taskAction(t.id, t.status === "paused" ? "resume" : "pause");
      toast(r.warning || (t.status === "paused" ? "Resumed." : "Paused."), r.warning ? "warn" : "ok");
    } catch (e) { toast((e as Error).message, "err"); }
    loadSched();
  };
  const runs = sched?.runs ?? [];
  return (
    <section className="bb-t bb-s8 bb-tasks">
      <div className="bb-th"><h3>Tasks</h3><span className="bb-n">{open.length} open</span><span className="bb-n">{live.length} scheduled</span><span className="sp" />
        <span className="meta">{done} of {b.items.length} done</span><span className="bb-pbar"><i style={{ width: `${b.items.length ? (done / b.items.length) * 100 : 0}%` }} /></span></div>
      <div className="bb-filter">
        <button className="bb-wchip all" aria-pressed={filter === "all"} onClick={() => setOnly("all")}>Everyone</button>
        {whos.map((w) => <button key={w.key} className="bb-wchip" aria-pressed={filter === w.key} onClick={() => setOnly(w.key)}><Avatar name={w.name} size={20} />{w.short} <em>{count(w.key)}</em></button>)}
        <span className="sp" />
        <div className="seg bb-seg" role="radiogroup" aria-label="Which tasks">
          {([["todo", "To-dos"], ["sched", "Scheduled"], ["all", "All"]] as const).map(([k, label]) => (
            <button key={k} role="radio" aria-checked={kind === k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>{label}</button>))}
        </div>
      </div>
      <div className="bb-tlist">
        {showT && showS && <div className="bb-tgroup">To-dos · {open.length} open</div>}
        {showT && mineFirst(b.items, (i) => i.assignee).map((it) => (
          <div key={it.id} className={`bb-task${it.done ? " done" : ""}${dim(it.assignee)}`}>
            <button className="bb-cb" role="checkbox" aria-checked={!!it.done} aria-label={it.text} onClick={() => act(() => api.updateBoardItem(b.id, it.id, { done: !it.done }))}>
              {!!it.done && <Icon name="check" size={12} />}</button>
            <span className="bb-tx" title={it.text}>{it.text}</span>
            {person(it.assignee)}
            <span className={`bb-due${it.done ? "" : it.due === b.today ? " today" : it.due && it.due < b.today ? " late" : ""}`}>{it.done ? "Done" : dueText(it.due, b.today)}</span>
            <button className="btn btn-ghost btn-icon btn-sm bb-rm" aria-label={`Remove ${it.text}`} onClick={() => act(() => api.deleteBoardItem(b.id, it.id))}><Icon name="x" size={13} /></button>
          </div>
        ))}
        {showT && b.items.length === 0 && <div className="bb-task"><span /><span className="meta">No tasks yet. Add the first one on the right.</span></div>}
        {showT && showS && <div className="bb-tgroup">Scheduled · {live.length}</div>}
        {showS && mineFirst(live, forWho).map((t) => (
          <div key={t.id} className={`bb-task sch${t.status === "paused" ? " off" : ""}${dim(forWho(t))}`}>
            <span className={`bb-sk ${t.type === "ai_task" ? "ai" : "rem"}`} title={t.type === "ai_task" ? "AI task" : "Reminder, no AI"}><Icon name={t.type === "ai_task" ? "spark" : "clock"} size={13} /></span>
            <span className="bb-tx2"><span className="bb-tx" title={t.title}>{t.title}</span>
              <span className="meta">{describeRule(t)} · {t.status === "paused" ? "paused" : t.status === "failed" ? "failed" : `next ${fmtWhen(t.next_run_at, t.timezone)}`} · {t.type === "ai_task" ? "AI task" : "reminder, no AI"}</span></span>
            {person(forWho(t))}
            <span className="bb-due"><Switch checked={t.status !== "paused"} disabled={t.status === "failed"} label={`${t.status === "paused" ? "Resume" : "Pause"} ${t.title}`} onChange={() => toggle(t)} /></span>
            <button className="btn btn-ghost btn-icon btn-sm bb-rm" aria-label={`Open ${t.title} in Tasks`} title="Edit, run now or delete in Tasks" onClick={() => onTasks(b.id)}><Icon name="arrow" size={13} /></button>
          </div>
        ))}
        {showS && sched?.error && <div className="bb-task sch"><span className="bb-sk bad"><Icon name="alert" size={13} /></span><span className="bb-tx2"><span className="bb-tx">Scheduling isn't running</span><span className="meta">{sched.error}</span></span></div>}
        {showS && !sched?.error && live.length === 0 && <div className="bb-task sch"><span className="bb-sk rem"><Icon name="clock" size={13} /></span>
          <span className="bb-tx2"><span className="bb-tx">{sched ? "Nothing is scheduled for this board yet" : "Loading…"}</span><span className="meta">A reminder to someone on the team, or an AI task whose result Donna sends.</span></span></div>}
        {!showT && runs.length > 0 && <div className="bb-tgroup">Recent runs · {runs.length}</div>}
        {!showT && runs.map((r) => {
          const ok = r.status === "succeeded", bad = r.status === "failed" || r.status === "missed";
          return (
            <div key={r.id} className={`bb-task sch${dim(r.deliver_contact_id ?? OWNER)}`}>
              <span className={`bb-sk ${ok ? "ok" : bad ? "bad" : "rem"}`}><Icon name={ok ? "check" : bad ? "x" : "clock"} size={12} /></span>
              <span className="bb-tx2"><span className="bb-tx">{r.title}</span><span className="meta">{(r.error || r.result || r.status.replace("_", " ")).slice(0, 140)}</span></span>
              {person(r.deliver_contact_id ?? OWNER)}
              <span className="bb-due">{new Date(r.scheduled_for).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" })}</span><span />
            </div>
          );
        })}
      </div>
      {!showT && <button className="bb-fill line" onClick={onSchedule}><Icon name="plus" size={15} /><span>Schedule another one for this board</span></button>}
    </section>
  );
}

/** A small month to pick a day from (no past days). It closes on a click outside or Escape. */
function MiniCal({ value, min, onPick, onClose }: { value: string; min: string; onPick: (day: string) => void; onClose: () => void }) {
  const [month, setMonth] = useState((value || min).slice(0, 7));
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const down = (e: MouseEvent) => { const t = e.target as Element; if (!box.current?.contains(t) && !t.closest?.("[data-cal]")) onClose(); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } };
    document.addEventListener("mousedown", down);
    document.addEventListener("keydown", key, true);
    return () => { document.removeEventListener("mousedown", down); document.removeEventListener("keydown", key, true); };
  }, [onClose]);
  const [y, m] = month.split("-").map(Number);
  const lead = (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7, count = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const shift = (n: number) => setMonth(new Date(Date.UTC(y, m - 1 + n, 1)).toISOString().slice(0, 7));
  return (
    <div className="bb-mcal" ref={box} role="dialog" aria-label="Pick a date">
      <div className="bb-mch">
        <button type="button" aria-label="Previous month" disabled={month <= min.slice(0, 7)} onClick={() => shift(-1)}><Icon name="back" size={14} /></button>
        <b>{new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" })}</b>
        <button type="button" aria-label="Next month" onClick={() => shift(1)}><Icon name="chevron" size={14} /></button>
      </div>
      <div className="bb-mcg">
        {["M", "T", "W", "T", "F", "S", "S"].map((d, i) => <em key={i}>{d}</em>)}
        {Array.from({ length: lead }, (_, i) => <span key={`l${i}`} />)}
        {Array.from({ length: count }, (_, i) => {
          const day = `${month}-${String(i + 1).padStart(2, "0")}`;
          return <button type="button" key={day} disabled={day < min} className={`${day === min ? "today" : ""}${day === value ? " on" : ""}`} onClick={() => onPick(day)}>{i + 1}</button>;
        })}
      </div>
    </div>
  );
}

const REPEATS = ["Once", "Daily", "Weekly", "Monthly"] as const;

function CreateTile({ b, whos, mode, setMode, input, act, onScheduled, onAdded }: {
  b: BoardFull; whos: Who[]; mode: "task" | "sched"; setMode: (m: "task" | "sched") => void; input: RefObject<HTMLInputElement>; act: Act;
  onScheduled: () => void; onAdded: () => void;
}) {
  const toast = useToast();
  const [text, setText] = useState("");
  const [who, setWho] = useState(OWNER);
  const [due, setDue] = useState<{ key: "" | "today" | "tomorrow" | "week" | "date"; day: string }>({ key: "tomorrow", day: addDays(b.today, 1) });
  const [sd, setSd] = useState({ day: addDays(b.today, 1), time: "10:00", rep: "Once" as (typeof REPEATS)[number], ai: false });
  const [cal, setCal] = useState(false);
  const [busy, setBusy] = useState(false);
  const closeCal = useCallback(() => setCal(false), []);
  const to = whos.some((w) => w.key === who) ? who : OWNER;
  const quick: ["today" | "tomorrow" | "week", string, string][] = [["today", "Today", b.today], ["tomorrow", "Tomorrow", addDays(b.today, 1)], ["week", "This week", weekEnd(b.today)]];
  const short = (day: string) => new Date(`${day}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const people = (
    <div className="bb-pick4">
      {whos.map((w) => <button type="button" key={w.key} className="bb-ochip p" aria-pressed={to === w.key} onClick={() => setWho(w.key)}><Avatar name={w.name} size={20} /><span>{w.short}</span></button>)}
    </div>
  );
  const submit = async () => {
    const words = text.trim();
    if (!words) { toast(mode === "sched" ? "Write what Donna should remind or do first." : "Write what needs doing first.", "warn"); input.current?.focus(); return; }
    setCal(false);
    if (mode === "task") {
      await act(() => api.addBoardItem(b.id, words, to, due.key ? due.day : ""), `Task added for ${to === OWNER ? "you" : whos.find((w) => w.key === to)!.short}.`);
      setText(""); onAdded();
      return;
    }
    const [h, m] = sd.time.split(":").map(Number), d = new Date(`${sd.day}T12:00:00`);
    const rule = sd.rep === "Daily" ? `${m} ${h} * * *` : sd.rep === "Weekly" ? `${m} ${h} * * ${d.getDay()}` : sd.rep === "Monthly" ? `${m} ${h} ${d.getDate()} * *` : null;
    const body: TaskInput = {
      title: words.slice(0, 200), type: sd.ai ? "ai_task" : "reminder", run_at: `${sd.day}T${sd.time}`, recurrence_type: rule ? "cron" : "once", recurrence_rule: rule,
      board_id: b.id, ...(sd.ai ? { prompt: words, permission_mode: "manual" as const } : { message: words }),
      ...(to === OWNER ? { notification_channels: ["in_app", "owner_chat"] } : { deliver_contact_id: to }),
    };
    setBusy(true);
    try {
      const t = await api.createTask(body);
      toast(t.warning || `Scheduled for ${to === OWNER ? "you" : whos.find((w) => w.key === to)!.short}: ${fmtWhen(t.next_run_at ?? t.run_at, t.timezone)}`, t.warning ? "warn" : "ok");
      setText(""); onScheduled();
    } catch (e) { toast((e as Error).message, "err"); }
    setBusy(false);
  };
  return (
    <form className="bb-t bb-create" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <div className="bb-th"><h3>{mode === "sched" ? "Schedule a task" : "Create task"}</h3><span className="sp" />
        <div className="seg bb-seg" role="radiogroup" aria-label="Kind of task">
          <button type="button" role="radio" aria-checked={mode === "task"} className={mode === "task" ? "on" : ""} onClick={() => { setMode("task"); setCal(false); }}>Task</button>
          <button type="button" role="radio" aria-checked={mode === "sched"} className={mode === "sched" ? "on" : ""} onClick={() => { setMode("sched"); setCal(false); }}>Scheduled</button>
        </div></div>
      <input className="input bb-inp" ref={input} value={text} maxLength={300} aria-label={mode === "sched" ? "What should Donna remind or do?" : "Task"} autoComplete="off"
        placeholder={mode === "sched" ? "What should Donna remind or do?" : "What needs doing?"} onChange={(e) => setText(e.target.value)} />
      {mode === "task" ? (<>
        <div className="bb-pick"><span className="bb-lbl">Assign to</span>{people}</div>
        <div className="bb-pick"><span className="bb-lbl">Due</span>
          <div className="bb-pick4">
            {quick.map(([key, label, day]) => <button type="button" key={key} className="bb-ochip" aria-pressed={due.key === key}
              onClick={() => setDue(due.key === key ? { key: "", day: "" } : { key, day })}><span>{label}</span></button>)}
            <button type="button" data-cal className="bb-ochip" aria-pressed={due.key === "date"} aria-expanded={cal} onClick={() => setCal(!cal)}>
              <Icon name="cal" size={13} /><span>{due.key === "date" ? short(due.day) : "Date"}</span></button>
          </div>
          {cal && <MiniCal value={due.day} min={b.today} onPick={(day) => { setDue({ key: "date", day }); setCal(false); }} onClose={closeCal} />}
        </div>
        <button className="btn btn-primary bb-go"><Icon name="plus" />Add task</button>
      </>) : (<>
        <div className="bb-pick"><span className="bb-lbl">Send to</span>{people}</div>
        <div className="bb-pick"><span className="bb-lbl">When</span>
          <div className="bb-pick4 when">
            <button type="button" data-cal className="bb-ochip" aria-expanded={cal} onClick={() => setCal(!cal)}><Icon name="cal" size={13} /><span>{dueText(sd.day, b.today)}</span></button>
            <input className="bb-ochip bb-time" type="time" required aria-label="Time" value={sd.time} onChange={(e) => e.target.value && setSd({ ...sd, time: e.target.value })} />
          </div>
          {cal && <MiniCal value={sd.day} min={b.today} onPick={(day) => { setSd({ ...sd, day }); setCal(false); }} onClose={closeCal} />}
        </div>
        <div className="bb-pick"><span className="bb-lbl">Repeat</span>
          <div className="bb-pick4">{REPEATS.map((r) => <button type="button" key={r} className="bb-ochip" aria-pressed={sd.rep === r} onClick={() => setSd({ ...sd, rep: r })}><span>{r}</span></button>)}</div></div>
        <div className={`bb-airow${sd.ai ? " on" : ""}`}>
          <Icon name={sd.ai ? "spark" : "clock"} size={16} />
          <span><b>{sd.ai ? "AI task" : "Reminder · no AI"}</b><small>{sd.ai ? "Donna works it out, then sends the result" : "Donna sends these words at that time"}</small></span>
          <Switch checked={sd.ai} label="Make it an AI task" onChange={(ai) => setSd({ ...sd, ai })} />
        </div>
        <button className="btn btn-primary bb-go" disabled={busy}><Icon name="clock" />{busy ? "Scheduling…" : "Schedule it"}</button>
      </>)}
    </form>
  );
}

/* ------------------------------------------------------------------ member schedule */
function ScheduleTile({ b, team, days, loadDay, onMeet, onAdd }: {
  b: BoardFull; team: BoardPerson[]; days: Record<string, TeamOverview>; loadDay: (day: string) => Promise<void>; onMeet: (s?: Seed) => void; onAdd: () => void;
}) {
  const toast = useToast();
  const [day, setDay] = useState(b.today);
  useEffect(() => { if (day !== b.today) loadDay(day); }, [day, b, loadDay]);
  const data = days[day];
  const ids = new Set(team.map((p) => p.contact_id));
  const rows = (data?.team ?? []).filter((r) => ids.has(r.contact_id));
  const span: Slot = data?.window ?? [480, 1380];
  const common = together(rows), first = common[0];
  const waiting = rows.filter((r) => !r.answered);
  const pct = (m: number) => `${((m - span[0]) / (span[1] - span[0])) * 100}%`;
  const ticks: number[] = [];
  for (let m = Math.ceil(span[0] / 180) * 180; m <= span[1]; m += 180) if (!first || (Math.abs(m - first[0]) >= 60 && Math.abs(m - first[1]) >= 60)) ticks.push(m);
  const ask = async () => {
    try {
      const r = await api.askTeam(waiting.map((w) => w.contact_id), day);
      toast(r.asked.length ? `Asked ${r.asked.join(", ")} on WhatsApp.` : `Couldn't reach them: ${r.skipped.join("; ") || "nobody to ask"}`, r.asked.length ? "ok" : "warn");
      loadDay(day);
    } catch (e) { toast((e as Error).message, "err"); }
  };
  return (
    <section className="bb-t bb-s12">
      <div className="bb-th"><h3>Member schedule</h3><span className="meta">{dayLabel(day, true)}</span><span className="sp" />
        <span className="legend"><span><i className="f" />Free</span><span><i className="g" />Usual hours</span><span><i className="m" />In a meeting</span><span><i className="bb-lv" />Free together</span></span>
        <div className="seg bb-seg" role="radiogroup" aria-label="Day">
          <button role="radio" aria-checked={day === b.today} className={day === b.today ? "on" : ""} onClick={() => setDay(b.today)}>Today</button>
          <button role="radio" aria-checked={day === addDays(b.today, 1)} className={day === addDays(b.today, 1) ? "on" : ""} onClick={() => setDay(addDays(b.today, 1))}>Tomorrow</button>
        </div>
        <input className="input bb-day" type="date" aria-label="Another day" min={b.today} value={day} onChange={(e) => e.target.value && setDay(e.target.value)} /></div>
      {team.length === 0 ? (
        <div className="bb-sfoot none"><span>Nobody from your team is on this board yet.</span><span className="sp" /><button className="btn btn-secondary" onClick={onAdd}><Icon name="useradd" />Add a team member</button></div>
      ) : !data ? <span className="meta">Loading…</span> : (<>
        <div className="bb-sgrid">
          {rows.map((r) => (
            <div key={r.contact_id} className="bb-srow">
              <span className="bb-sname"><Avatar name={r.name} size={28} />
                <span className="bb-cw"><b>{firstName(r.name)}</b><small className={r.answered ? "" : "no"} title={r.answered ? r.text : undefined}>{r.answered ? r.text || "Answered" : r.asked ? "Asked, no answer" : "Not asked"}</small></span></span>
              <FreeBar span={span} free={r.slots} guess={r.guess} busy={data.meetings.filter((m) => m.attendees.some((a) => a.contact_id === r.contact_id)).flatMap(meetingSpan)} />
            </div>
          ))}
          <div className="bb-marks" aria-hidden="true">
            {ticks.map((m) => <span key={m} className="bb-tk" style={{ left: pct(m) }}><em>{clock(m)}</em></span>)}
            {first && (<>
              <span className="bb-win" style={{ left: pct(first[0]), width: `calc(${pct(first[1])} - ${pct(first[0])})` }} />
              <span className="bb-mk" style={{ left: pct(first[0]) }}><em>{clock(first[0])}</em></span>
              <span className="bb-mk" style={{ left: pct(first[1]) }}><em>{clock(first[1])}</em></span>
            </>)}
          </div>
        </div>
        <div className="bb-sfoot">
          <span>{first ? <>Free together <b>{common.map(([s, e]) => `${clock(s)} – ${clock(e)}`).join(", ")}</b>{waiting.length > 0 && ` (without ${waiting.map((w) => firstName(w.name)).join(", ")})`}</>
            : waiting.length === rows.length ? "Nobody has answered for this day yet. Dashed bars are their usual free hours." : "They have no free time in common on this day."}</span>
          <span className="sp" />
          {waiting.length > 0 && <button className="btn btn-secondary" onClick={ask}><Icon name="send" />Ask {waiting.length === 1 ? firstName(waiting[0].name) : "them"} on WhatsApp</button>}
          <button className="btn btn-primary" onClick={() => onMeet(first ? { day, start: hhmm(first[0]) } : { day })}><Icon name="video" />{first ? `Schedule a Meet at ${clock(first[0])}` : "Schedule a Meet"}</button>
        </div>
      </>)}
    </section>
  );
}

/* ------------------------------------------------------------------ the client */
const BRIEF: [key: "about" | "offer" | "context", title: string, icon: string, hint: string, placeholder: string][] = [
  ["about", "About the client", "globe", "who they are and what they do",
    "Who they are, what the business does, how big it is, where they are, and how they found you."],
  ["offer", "What we're offering", "flag", "the work and what is included",
    "What you are building or doing for them, what is included and what is not, the price and the timeline."],
  ["context", "Context to remember", "bulb", "for you and Donna only",
    "How they like to work, who decides, budget limits, past history, and anything to be careful about."],
];
const FACTS: [key: string, label: string, placeholder: string][] = [["industry", "Industry", "Healthcare, retail…"], ["location", "Location", "City, country"],
  ["website", "Website", "example.com"], ["since", "Client since", "March 2026"], ["value", "Proposed value", "₹ —"]];

/** Who the client is, what we are offering them, and context to remember. Saved when you click away. */
function ClientBrief({ b, clients, act, onTab, onProfile }: {
  b: BoardFull; clients: BoardPerson[]; act: Act; onTab: (t: Tab) => void; onProfile: (key: string) => void;
}) {
  const site = (b.props.website ?? "").trim();
  const link = site && !/\s/.test(site) ? (/^https?:\/\//i.test(site) ? site : `https://${site}`) : "";
  const fact = (key: string, value: string) => {
    if (value.trim() === (b.props[key] ?? "")) return;
    const props = { ...b.props, [key]: value.trim() };
    act(() => api.updateBoard(b.id, { props }), "Saved.");
  };
  return (<>
    {BRIEF.map(([key, title, icon, hint, placeholder], i) => (
      <section key={key} className={`bb-t bb-brief ${i === 0 ? "bb-s8" : ""}`}>
        <div className="bb-th"><h3><Icon name={icon} size={15} />{title}</h3><span className="sp" /><span className="meta bb-1l">{hint}</span></div>
        <textarea className="input textarea bb-btext" key={`${key}${b[key]}`} defaultValue={b[key]} aria-label={title} placeholder={placeholder} maxLength={4000}
          onBlur={(e) => e.target.value.trim() !== b[key] && act(() => api.updateBoard(b.id, { [key]: e.target.value }), "Saved.")} />
      </section>
    ))}
    <section className="bb-t bb-facts">
      <div className="bb-th"><h3>Key facts</h3></div>
      <div className="bb-flist">
        {FACTS.map(([key, label, placeholder]) => (
          <label key={key} className="bb-fact"><span className="bb-lbl">{label}</span>
            <input key={`${key}${b.props[key] ?? ""}`} defaultValue={b.props[key] ?? ""} placeholder={placeholder} maxLength={200} onBlur={(e) => fact(key, e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()} />
            {key === "website" && link && <a href={link} target="_blank" rel="noreferrer" aria-label="Open the website" title="Open the website"><Icon name="arrow" size={13} /></a>}
          </label>
        ))}
      </div>
      <div className="bb-th bb-sub"><h3>Their people</h3><span className="bb-n">{clients.length}</span><span className="sp" />
        <button className="btn btn-secondary btn-sm" onClick={() => onTab("people")}><Icon name="plus" size={13} />Add</button></div>
      <div className="bb-cpeople">
        {clients.map((p) => (
          <button key={p.id} className="bb-cp" onClick={() => onProfile(`c${p.id}`)}>
            <Avatar name={p.name} size={30} /><span className="bb-cw"><b>{p.name}</b><span className="meta bb-1l">{[p.role_label, p.email].filter(Boolean).join(" · ")}</span></span>
          </button>
        ))}
        {clients.length === 0 && <p className="meta">Nobody from the client yet. Add them in People; they only get email invites.</p>}
      </div>
      <p className="meta bb-foot">Donna reads this page for her suggestions, for this board's AI tasks and when you ask her about the client. The status your team gets on WhatsApp doesn't include it.</p>
    </section>
  </>);
}

/* ------------------------------------------------------------------ calendar */
function Calendar({ b, upcoming, load, onMeet }: { b: BoardFull; upcoming: BoardMeeting[]; load: () => void; onMeet: (seed?: Seed) => void }) {
  const [month, setMonth] = useState(b.today.slice(0, 7));
  const [scope, setScope] = useState<"one" | "all">("one");
  const [sel, setSel] = useState(b.today);
  const [all, setAll] = useState<BoardMeeting[]>([]);
  const first = `${month}-01`;
  const cells = useMemo(() => {
    const lead = (new Date(`${first}T12:00:00Z`).getUTCDay() + 6) % 7;                       // Monday first
    const grid = Array.from({ length: 42 }, (_, i) => addDays(first, i - lead));
    return grid[35].slice(0, 7) === first.slice(0, 7) ? grid : grid.slice(0, 35);            // drop a last row that is all next month
  }, [first]);
  useEffect(() => {
    if (scope !== "all") return;
    let on = true;
    api.meetings(cells[0], cells[cells.length - 1]).then((m) => on && setAll(m)).catch(() => {});
    return () => { on = false; };
  }, [scope, cells, b]);
  const list = (scope === "all" ? all : b.meetings).filter((m) => m.status !== "cancelled");
  const on = (day: string) => list.filter((m) => m.day === day).sort((x, y) => x.start.localeCompare(y.start));
  const shift = (n: number) => {
    const d = new Date(`${first}T12:00:00Z`);
    d.setUTCMonth(d.getUTCMonth() + n);
    setMonth(d.toISOString().slice(0, 7));
  };
  const withClient = (m: BoardMeeting) => m.attendees.some((a) => a.kind === "client");
  const later = upcoming.filter((m) => m.day !== sel).slice(0, 3);
  return (<>
    <section className="bb-t bb-s8">
      <div className="bb-th">
        <button className="btn btn-ghost btn-icon btn-sm" aria-label="Previous month" onClick={() => shift(-1)}><Icon name="back" size={14} /></button>
        <h3 className="bb-month">{new Date(`${first}T12:00:00`).toLocaleDateString("en-GB", { month: "long", year: "numeric" })}</h3>
        <button className="btn btn-ghost btn-icon btn-sm" aria-label="Next month" onClick={() => shift(1)}><Icon name="chevron" size={14} /></button>
        <span className="sp" />
        <span className="legend"><span><i className="c" />With client</span><span><i className="t" />Team only</span><span><i className="s" />Waiting for you</span></span>
        <div className="seg bb-seg" role="radiogroup" aria-label="Which meetings">
          <button role="radio" aria-checked={scope === "one"} className={scope === "one" ? "on" : ""} onClick={() => setScope("one")}>This board</button>
          <button role="radio" aria-checked={scope === "all"} className={scope === "all" ? "on" : ""} onClick={() => setScope("all")}>All boards</button>
        </div>
      </div>
      <div className="cal bb-cal" style={{ gridTemplateRows: `auto repeat(${cells.length / 7},minmax(72px,1fr))` }}>
        {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => <span key={d} className="dow">{d}</span>)}
        {cells.map((day) => (
          <button key={day} className={`cell ${day.slice(0, 7) !== month ? "out" : ""} ${day === b.today ? "today" : ""} ${day === sel ? "sel" : ""}`} onClick={() => setSel(day)}>
            <span className="num">{Number(day.slice(8))}</span>
            {on(day).slice(0, 2).map((m) => (
              <span key={m.id} className={`ev ${m.status === "suggested" ? "s" : withClient(m) ? "c" : "t"} ${m.status === "done" ? "past" : ""}`}>
                {m.start ? clock(toMin(m.start)) : "?"} {m.title}</span>
            ))}
            {on(day).length > 2 && <span className="more">+{on(day).length - 2} more</span>}
          </button>
        ))}
      </div>
    </section>
    <section className="bb-t">
      <div className="bb-th"><h3>{dayLabel(sel, true)}</h3></div>
      <div>{on(sel).length === 0 ? <p className="meta">Nothing on this day.</p>
        : on(sel).map((m) => <MeetingRow key={m.id} m={m} showBoard={scope === "all"} showDay={false} onChanged={load} />)}</div>
      {sel >= b.today && <button className="btn btn-secondary" onClick={() => onMeet({ day: sel })}><Icon name="video" />Schedule a Meet on this day</button>}
      <div className="bb-th bb-sub"><h3>Coming up</h3><span className="bb-n">{later.length}</span></div>
      <div className="bb-grow">{later.length === 0 ? <p className="meta">No other meeting is planned.</p> : later.map((m) => <MeetingRow key={m.id} m={m} onChanged={load} />)}</div>
    </section>
  </>);
}

/* ------------------------------------------------------------------ progress and notes */
function Timeline({ b, entries, act }: { b: BoardFull; entries: BoardFull["entries"]; act: Act }) {
  if (!entries.length) return <p className="meta">Nothing here yet.</p>;
  return (
    <div className="tl">
      {entries.map((e) => (
        <div key={e.id} className={`tli ${e.kind}`}>
          <div className="tl-h"><b>{ENTRY_LABEL[e.kind]}</b><time>{stamp(e.at)}</time>
            <span className={`src ${e.source}`}>{[e.author, SOURCE[e.source as keyof typeof SOURCE]].filter(Boolean).join(" ")}</span>
            <button className="btn btn-ghost btn-icon btn-sm rm" aria-label="Delete this entry" onClick={() => act(() => api.deleteBoardEntry(b.id, e.id))}><Icon name="x" size={13} /></button>
          </div>
          <div className="tl-b">{e.text}</div>
        </div>
      ))}
    </div>
  );
}

function Progress({ b, act }: { b: BoardFull; act: Act }) {
  const [text, setText] = useState("");
  const [kind, setKind] = useState("update");
  const at = b.stages.indexOf(b.stage);
  const add = () => text.trim() && act(() => api.addBoardEntry(b.id, text, kind)).then(() => setText(""));
  return (<>
    <section className="bb-t bb-s8">
      <div className="bb-th"><h3>Progress log</h3><span className="bb-n">{b.entries.length}</span></div>
      <form className="logbox" onSubmit={(e) => { e.preventDefault(); add(); }}>
        <select className="select" aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="update">Update</option><option value="decision">Decision</option><option value="note">Note</option></select>
        <input className="input grow" value={text} placeholder="Log an update: what happened, what was decided…" aria-label="Update" onChange={(e) => setText(e.target.value)} />
        <button className="btn btn-primary" disabled={!text.trim()}>Add</button>
      </form>
      <Timeline b={b} entries={b.entries} act={act} />
    </section>
    <section className="bb-t bb-journey">
      <div className="bb-th"><h3>Stage journey</h3><span className="sp" /><span className="meta">{at + 1} of {b.stages.length}</span></div>
      <div className="bb-jlist">
        {b.stages.map((s, i) => (
          <button key={s} className={`bb-jr ${i < at ? "d" : i === at ? "n" : ""}`} aria-current={i === at ? "step" : undefined}
            onClick={() => i !== at && act(() => api.updateBoard(b.id, { stage: s }), `Moved to ${s}.`)}>
            <i>{i < at ? <Icon name="check" size={12} /> : i + 1}</i><b>{s}</b><span className="meta">{i < at ? "done" : i === at ? "now" : "move here"}</span>
          </button>
        ))}
      </div>
      <p className="meta bb-foot">Click a stage to move the board there. Each move is logged.</p>
    </section>
  </>);
}

function Notes({ b, act }: { b: BoardFull; act: Act }) {
  const [text, setText] = useState("");
  const notes = b.entries.filter((e) => e.kind === "meeting");
  return (<>
    <section className="bb-t">
      <div className="bb-th"><h3><Icon name="mic" size={15} />Add meeting notes</h3></div>
      <p className="meta">Paste the summary from Wispr, or type your own. It goes into this board's progress and Donna reads it for her suggestions.
        After a booked meeting, Donna also asks the board's admin on WhatsApp how it went and logs the answer here.</p>
      <textarea className="input textarea bb-notes" value={text} placeholder={"Summary\n- …\n\nAction items\n- …"} aria-label="Meeting notes" onChange={(e) => setText(e.target.value)} />
      <button className="btn btn-primary" disabled={!text.trim()} onClick={() => act(() => api.addBoardEntry(b.id, text, "meeting"), "Added to the board.").then(() => setText(""))}>Add notes</button>
    </section>
    <section className="bb-t bb-s8">
      <div className="bb-th"><h3>Meeting notes</h3><span className="bb-n">{notes.length}</span></div>
      <Timeline b={b} entries={notes} act={act} />
    </section>
  </>);
}

/* ------------------------------------------------------------------ people */
function People({ b, whos, clients, rowOf, act, onAdd, onProfile }: {
  b: BoardFull; whos: Who[]; clients: BoardPerson[]; rowOf: (key: string) => TeamDay | undefined; act: Act; onAdd: () => void; onProfile: (key: string) => void;
}) {
  const [c, setC] = useState({ name: "", email: "", phone: "", role: "Client owner" });
  const open = (key: string) => b.items.filter((i) => !i.done && i.assignee === key).length;
  const toast = useToast();
  const [at, setAt] = useState(b.ask_time || "22:00");
  useEffect(() => { if (b.ask_time) setAt(b.ask_time); }, [b.ask_time]);
  const admins = whos.filter((w) => w.person?.role === "admin").map((w) => firstName(w.name));
  const team = whos.filter((w) => w.person).length;
  const setAsk = (time: string) => act(() => api.updateBoard(b.id, { ask_time: time }),
    time ? `Donna will ask this board's team every evening at ${clock(toMin(time))}.` : "Evening ask switched off.");
  const askNow = () => act(async () => {
    const r = await api.askBoard(b.id);
    toast([r.asked.length ? `Asked ${r.asked.join(", ")}.` : "", r.answered.length ? `Already answered: ${r.answered.join(", ")}.` : "",
      r.skipped.length ? `Couldn't reach ${r.skipped.join(", ")}.` : ""].filter(Boolean).join(" ") || "Nobody to ask on this board yet.");
  });
  return (<>
    <div className="bb-t bb-s12 bb-ask">
      <div className="bb-th"><h3><Icon name="clock" size={15} />Evening ask</h3>
        <span className="meta">On WhatsApp, Donna asks this board's team when they are free the next day</span></div>
      <div className="bb-askrow">
        <Switch checked={!!b.ask_time} label="Ask this board's team every evening" disabled={team === 0} onChange={(v) => setAsk(v ? at : "")} />
        <input className="input" type="time" aria-label="Time of the evening ask" value={at} disabled={team === 0}
          onChange={(e) => setAt(e.target.value)} onBlur={() => { if (b.ask_time && at && at !== b.ask_time) setAsk(at); }} />
        <span className="meta">{team === 0 ? "Add a team member first."
          : `${b.ask_time ? `Every evening at ${clock(toMin(b.ask_time))}${b.ask_by && b.ask_by !== "You" ? `, set by ${b.ask_by}` : ""}. ` : "Off. "}${
            admins.length ? `Each answer also goes to ${admins.join(" and ")} (board admin).` : "Make someone board admin and each answer goes to them too."}`}</span>
        <button className="btn btn-secondary" disabled={team === 0} onClick={askNow}><Icon name="whatsapp" />Ask now</button>
      </div>
    </div>
    <div className="bb-pgrid">
      {whos.map((w) => {
        const [st, txt] = w.key === OWNER ? ["own", "Your board"] : freeNow(rowOf(w.key)), n = open(w.key);
        return (
          <div key={w.key} className="bb-pc" style={tint(w.colour)}>
            <div className="bb-band" /><Face w={w} size={52} /><b>{w.name}</b>
            <span className="bb-role">{w.key === OWNER ? "Owner" : [w.person!.role_label, w.person!.title].filter(Boolean).join(" · ")}</span>
            <span className="bb-mm"><i className={`bb-dot ${st}`} />{txt} · {n} open</span>
            {w.person ? (
              <select className="select" aria-label={`Role of ${w.name}`} value={w.person.role} onChange={(e) => act(() => api.updateBoardPerson(b.id, w.person!.id, { role: e.target.value }))}>
                {Object.entries(b.roles).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select>
            ) : <span className="meta bb-note">Full access</span>}
            <button className="btn btn-secondary btn-sm" onClick={() => onProfile(w.key)}>View profile</button>
          </div>
        );
      })}
      {clients.map((p) => (
        <div key={p.id} className="bb-pc" style={tint(tileColour(p.name))}>
          <div className="bb-band" /><Face w={{ name: p.name, colour: tileColour(p.name) }} size={52} /><b>{p.name}</b>
          <span className="bb-role">Client · {p.role_label}</span>
          <span className="bb-mm"><Icon name="mail" size={12} />{p.email || "No email: no invites"}</span>
          <span className="meta bb-note">No WhatsApp from Donna</span>
          <button className="btn btn-secondary btn-sm" onClick={() => onProfile(`c${p.id}`)}>View profile</button>
        </div>
      ))}
      <button className="bb-pc add" onClick={onAdd}><Icon name="useradd" size={22} /><b>Add a team member</b><span className="meta">Someone you created in Team</span></button>
    </div>
    <form className="bb-t bb-s12 bb-addclient" onSubmit={(e) => { e.preventDefault(); act(() => api.addBoardPerson(b.id, c), `${c.name} added.`).then(() => setC({ name: "", email: "", phone: "", role: "Client owner" })); }}>
      <div className="bb-th"><h3>Add a client person</h3><span className="meta">Donna never messages them on WhatsApp; they get calendar invites by email</span></div>
      <div className="bb-row">
        <input className="input" placeholder="Name" aria-label="Client person's name" required value={c.name} onChange={(e) => setC({ ...c, name: e.target.value })} />
        <input className="input" placeholder="Email (for invites)" aria-label="Email" type="email" value={c.email} onChange={(e) => setC({ ...c, email: e.target.value })} />
        <input className="input" placeholder="Phone" aria-label="Phone" value={c.phone} onChange={(e) => setC({ ...c, phone: e.target.value })} />
        <input className="input" placeholder="Role" aria-label="Role" value={c.role} onChange={(e) => setC({ ...c, role: e.target.value })} />
        <button className="btn btn-primary" disabled={!c.name.trim()}><Icon name="plus" />Add</button>
      </div>
    </form>
  </>);
}

/** Someone's card: what they have on this board and when they are free today. */
function Profile({ b, client, who, row, live, span, act, onClose }: {
  b: BoardFull; client?: BoardPerson; who?: Who; row?: TeamDay; live: ScheduledTask[]; span: Slot; act: Act; onClose: () => void;
}) {
  const w = who ?? null;
  const name = client?.name ?? w!.name, colour = client ? tileColour(client.name) : w!.colour;
  const mine = w ? b.items.filter((i) => !i.done && i.assignee === w.key) : [];
  const theirs = w ? live.filter((t) => (t.deliver_contact_id ?? OWNER) === w.key) : [];
  const freeMin = row?.answered ? row.slots.reduce((n, [s, e]) => n + e - s, 0) : null;
  const leave = (id: number) => act(() => api.removeBoardPerson(b.id, id), `${name} is off this board.`).then(onClose);
  const toast = useToast();
  return (
    <Dialog open onClose={onClose} labelledBy="pf-name" className="task-dlg bb-prof">
      <div className="bb-pband" style={tint(colour)}><button className="btn btn-secondary btn-icon btn-sm" onClick={onClose} aria-label="Close"><Icon name="x" size={14} /></button></div>
      <div className="bb-pbody" style={tint(colour)}>
        <Face w={{ name, colour, admin: w?.admin }} size={68} />
        <div><h3 id="pf-name">{name}</h3><span className="bb-role">{client ? `Client · ${client.role_label}` : w!.key === OWNER ? "Owner" : [w!.person!.role_label, w!.person!.title].filter(Boolean).join(" · ")}</span></div>
        {client ? (<>
          <p className="meta">Client people only get email invites to meetings. Donna never messages them on WhatsApp.</p>
          <div className="bb-pstats two"><div><b>{client.email || "—"}</b><span>email for invites</span></div><div><b>{client.phone || "—"}</b><span>phone</span></div></div>
          <div className="bb-pact"><span /><button className="btn btn-danger" onClick={() => leave(client.id)}>Remove from board</button></div>
        </>) : (<>
          <div className="bb-pstats">
            <div><b>{mine.length}</b><span>open tasks</span></div>
            <div><b>{theirs.length}</b><span>scheduled</span></div>
            <div><b>{w!.key === OWNER ? "—" : freeMin === null ? "?" : `${Math.round(freeMin / 6) / 10} h`}</b><span>free today</span></div>
          </div>
          {w!.key !== OWNER && (<>
            <span className="bb-lbl">Free today · {clock(span[0])} to {clock(span[1])}{row && !row.answered ? " · usual hours, not answered" : ""}</span>
            <FreeBar span={span} free={row?.slots ?? []} guess={row?.guess ?? []} />
          </>)}
          <span className="bb-lbl">Tasks on this board</span>
          <div className="bb-ptasks">
            {mine.map((t) => <div key={t.id}><span>{t.text}</span><span className="meta">{dueText(t.due, b.today)}</span></div>)}
            {theirs.map((t) => <div key={t.id}><span className="bb-ic"><Icon name={t.type === "ai_task" ? "spark" : "clock"} size={13} />{t.title}</span><span className="meta">{describeRule(t)}</span></div>)}
            {mine.length + theirs.length === 0 && <div><span className="meta">Nothing open.</span></div>}
          </div>
          {w!.person && (
            <div className="bb-pwel">
              <span className="bb-ic"><Icon name="whatsapp" size={14} />{w!.person.invited_at
                ? `Welcomed on WhatsApp · ${new Date(w!.person.invited_at * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" })}`
                : w!.person.reachable ? "Not told about this board yet" : "Can't be messaged on WhatsApp"}</span>
              <button className="btn btn-secondary btn-sm" disabled={!w!.person.reachable}
                onClick={() => act(async () => { toast((await api.inviteBoardPerson(b.id, w!.person!.id)).message); })}>
                {w!.person.invited_at ? "Send again" : "Send welcome"}</button>
            </div>
          )}
          {w!.person && (
            <div className="bb-pact">
              <select className="select" aria-label="Role on this board" value={w!.person.role} onChange={(e) => act(() => api.updateBoardPerson(b.id, w!.person!.id, { role: e.target.value }))}>
                {Object.entries(b.roles).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select>
              <button className="btn btn-danger" onClick={() => leave(w!.person!.id)}>Remove from board</button>
            </div>
          )}
        </>)}
      </div>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ cover and picture */
function useUpload(b: BoardFull, slot: "cover" | "icon", act: Act, onDone: () => void) {
  const toast = useToast();
  return (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (!IMAGE_TYPES.includes(file.type)) return toast("Use a JPEG, PNG or WebP picture.", "warn");
    if (file.size > 6 * 1024 * 1024) return toast("That picture is over 6 MB.", "warn");
    act(() => api.boardImage(b.id, slot, file), slot === "cover" ? "Your cover photo is on the board." : "Your picture is on the board.").then(onDone);
  };
}

function CoverSheet({ b, act, onClose }: { b: BoardFull; act: Act; onClose: () => void }) {
  const upload = useUpload(b, "cover", act, onClose);
  const own = b.cover && !b.cover.startsWith("builtin:");
  return (
    <Dialog open onClose={onClose} labelledBy="cv-title" className="task-dlg wide">
      <div className="dlg">
        <DialogHead id="cv-title" eyebrow={b.name} title="Cover picture" onClose={onClose} />
        <div className="dlg-body">
          <div className="bb-uprow">
            <label className="bb-upl"><Icon name="upload" size={18} /><span>{own ? "Upload another photo" : "Upload your own photo"}<small>JPEG, PNG or WebP · up to 6 MB</small></span>
              <input type="file" hidden accept={IMAGE_TYPES.join(",")} onChange={upload} /></label>
            {own && <span className="bb-cth on"><Cover cover={b.cover} /><span>Your photo</span></span>}
          </div>
          <div className="bb-cgrid">
            {COVERS.map((c) => (
              <button key={c.id} className={`bb-cth${b.cover === `builtin:${c.id}` ? " on" : ""}`} onClick={() => act(() => api.updateBoard(b.id, { cover: `builtin:${c.id}` })).then(onClose)}>
                <Cover cover={`builtin:${c.id}`} /><span>{c.name}</span></button>
            ))}
          </div>
          {own && <span className="help">Choosing a built-in cover replaces your photo.</span>}
        </div>
      </div>
    </Dialog>
  );
}

function PictureSheet({ b, act, onClose }: { b: BoardFull; act: Act; onClose: () => void }) {
  const upload = useUpload(b, "icon", act, onClose);
  const own = b.icon && !b.icon.startsWith("builtin:");
  const pick = (icon: string) => act(() => api.updateBoard(b.id, { icon })).then(onClose);
  return (
    <Dialog open onClose={onClose} labelledBy="pp-title" className="task-dlg wide">
      <div className="dlg">
        <DialogHead id="pp-title" eyebrow={b.name} title="Profile picture" onClose={onClose} />
        <div className="dlg-body">
          <span className="bb-lbl">Your own</span>
          <div className="bb-pics">
            <label className={`bb-upl ${own ? "ten" : "eleven"}`}><Icon name="upload" size={18} /><span>{own ? "Upload another picture" : "Upload your own picture"}<small>JPEG, PNG or WebP · up to 6 MB</small></span>
              <input type="file" hidden accept={IMAGE_TYPES.join(",")} aria-label="Upload your own picture" onChange={upload} /></label>
            {own && <span className="bb-pt on" title="Your picture"><BoardIcon name={b.name} icon={b.icon} size={52} /></span>}
            <button className={`bb-pt${b.icon === "" ? " on" : ""}`} aria-label="Use the first letter" title="First letter" onClick={() => pick("")}><BoardIcon name={b.name} icon="" size={52} /></button>
          </div>
          {PICTURE_SETS.map((set) => (
            <div key={set.name}>
              <span className="bb-lbl">{set.name} · {set.hint}</span>
              <div className="bb-pics">
                {set.ids.map((p) => <button key={p} className={`bb-pt${b.icon === `builtin:${p}` ? " on" : ""}`} aria-label="Use this picture" onClick={() => pick(`builtin:${p}`)}>
                  <BoardIcon name={b.name} icon={`builtin:${p}`} size={52} /></button>)}
              </div>
            </div>
          ))}
          {own && <span className="help">Choosing a built-in picture replaces yours.</span>}
        </div>
      </div>
    </Dialog>
  );
}

/** Add a team member = put someone who already exists in Team on this board. New people are created in Team. */
function AddMember({ b, act, onClose, onTeam }: { b: BoardFull; act: Act; onClose: () => void; onTeam: () => void }) {
  const [who, setWho] = useState(b.team[0]?.contact_id ?? "");
  const [role, setRole] = useState("member");
  const [tell, setTell] = useState(true);
  const toast = useToast();
  const picked = b.team.find((m) => m.contact_id === who);
  const can = !!picked?.reachable, name = picked ? firstName(picked.name) : "them";
  return (
    <Dialog open onClose={onClose} labelledBy="am-title" className="task-dlg">
      <div className="dlg">
        <DialogHead id="am-title" eyebrow={b.name} title="Add a team member" onClose={onClose} />
        <div className="dlg-body">
          {b.team.length === 0 ? (
            <Result kind="busy">Everyone on your team is already on this board. To bring in someone new, create them in Team first.</Result>
          ) : (<>
            <div className="who-list pick" role="radiogroup" aria-label="Team member">
              {b.team.map((m) => (
                <button key={m.contact_id} type="button" role="radio" aria-checked={who === m.contact_id} className={`who-chip ${who === m.contact_id ? "on" : ""}`} onClick={() => setWho(m.contact_id)}>
                  <Avatar name={m.name} size={22} />{m.name}{m.title && <span className="meta">{m.title}</span>}</button>
              ))}
            </div>
            <div className="field"><label htmlFor="am-role">Role on this board</label>
              <select className="select" id="am-role" value={role} onChange={(e) => setRole(e.target.value)}>
                {Object.entries(b.roles).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select>
              <span className="help">On WhatsApp everyone can read the status, log updates and tick off tasks. A team lead also adds tasks and sees when
                the team is free; a lead and a point of contact can ask for a meeting. A board admin also books meetings, adds team members, asks the
                team for their schedule and gets every answer.</span></div>
            <div className="srow"><div className="grow"><b>Tell {name} on WhatsApp</b>
              <span>{can ? "Donna sends a welcome: the board, their role and what they can do there." : `Donna can't message ${name}: no WhatsApp number, or switched off in Contacts.`}</span></div>
              <Switch checked={tell && can} disabled={!can} label="Tell them on WhatsApp" onChange={setTell} /></div>
          </>)}
        </div>
        <div className="dlg-foot">
          <button className="linkbtn" onClick={() => { onClose(); onTeam(); }}>Create a team member in Team</button>
          <span className="grow" />
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={!who} onClick={() => act(async () => {
            const people = await api.addBoardPerson(b.id, { contact_id: who, role, invite: tell && can });
            const told = people.find((p) => p.contact_id === who)?.invited_at;
            toast(!(tell && can) ? "Added to the board." : told ? `Added, and Donna told ${name} on WhatsApp.` : `Added, but the WhatsApp message to ${name} didn't go out.`);
          }).then(onClose)}>{tell && can ? "Add and tell them" : "Add to board"}</button>
        </div>
      </div>
    </Dialog>
  );
}
