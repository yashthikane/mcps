/* One client board as a signed-in teammate sees it: the same bento, with only what their role on this board allows
   (`board.me`, from donna/member_web.py). Nothing here is editable unless a right says so; the server checks each
   action again. The owner's page is Board.tsx. */
import { useCallback, useEffect, useState, type CSSProperties } from "react";
import { api, type BoardFull, type BoardRights } from "../api";
import { Icon } from "../icons";
import { Avatar, BoardIcon, clock, Cover, dayLabel, firstName, MeetingRow, ScheduleMeet, toMin } from "./boardKit";
import { tileColour } from "./Contacts";
import { useToast } from "./ui";

type Tab = "overview" | "client" | "people";
type Act = (fn: () => Promise<unknown>, done?: string) => Promise<void>;
const SECTIONS: [Tab, string, string, string][] = [["overview", "Overview", "board", "#A855F7"], ["client", "Client", "doc", "#FB923C"], ["people", "People", "users", "#F472B6"]];
const FACTS: [string, string][] = [["industry", "Industry"], ["location", "Location"], ["website", "Website"], ["since", "Client since"]];
const ENTRY_ICON = { update: "pen", meeting: "video", decision: "flag", stage: "arrow", note: "note" } as const;
const stamp = (at: number) => new Date(at * 1000).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true });
const tint = (c: string) => ({ "--c": c }) as CSSProperties;
/** What a role's rights on this board come to, in a few words. */
const allowed = (me: BoardRights) => [me.log && "log updates", me.task_done && "tick off tasks", me.add_task && "add and assign tasks",
  me.schedule && (me.book ? "book meetings" : "ask for meetings"), me.stage && "move the stage", me.add_member && "add people"].filter(Boolean) as string[];

export default function MemberBoard({ id, onBack }: { id: string; onBack: () => void }) {
  const toast = useToast();
  const [b, setB] = useState<BoardFull | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  const [meet, setMeet] = useState(false);
  const load = useCallback(async () => {
    try { setB(await api.board(id)); } catch (e) { toast((e as Error).message, "err"); onBack(); }
  }, [id, toast, onBack]);
  useEffect(() => { load(); }, [load]);
  const act = useCallback<Act>(async (fn, done) => {
    try { await fn(); if (done) toast(done); await load(); } catch (e) { toast((e as Error).message, "err"); }
  }, [load, toast]);

  if (!b) return <div className="page boards bb"><span className="meta">Loading…</span></div>;
  const me: BoardRights = b.me ?? { owner: false };
  const team = b.people.filter((p) => p.kind === "team"), clients = b.people.filter((p) => p.kind === "client");
  const upcoming = b.meetings.filter((m) => (m.status === "suggested" || m.status === "booked") && m.day >= b.today);
  const open = b.items.filter((i) => !i.done);
  const late = open.filter((i) => i.due && i.due < b.today).length, dueToday = open.filter((i) => i.due === b.today).length;
  const at = b.stages.indexOf(b.stage), next = b.stages[at + 1];
  const m = upcoming[0];
  const can = allowed(me);
  const counts: Record<Tab, number> = { overview: open.length, client: 0, people: b.people.length };

  return (
    <div className="page boards bb mb">
      <div className="bb-grid">
        <Cover cover={b.cover} className="bb-hero">
          <div className="bb-shade" />
          <div className="bb-htop">
            <span className="bb-glass"><button className="bb-back" onClick={onBack}>Boards</button><Icon name="chevron" size={12} /><b>{b.name}</b></span>
            <span className="sp" />
            <span className="bb-chip"><i />{b.stage}</span>
            <span className="bb-glass"><Icon name="shield" size={13} />You: {me.role_label}</span>
          </div>
          <div className="bb-hbot">
            <span className="bb-pp mb-pp"><BoardIcon name={b.name} icon={b.icon} size={74} /></span>
            <div className="bb-names"><div className="bb-title mb-ro">{b.name}</div>{b.tagline && <div className="bb-tagline mb-ro">{b.tagline}</div>}</div>
          </div>
        </Cover>
        <section className="bb-t bb-s3 bb-team">
          <div className="bb-th"><span className="bb-lbl">Team · {team.length}</span></div>
          <div className="bb-mcards">
            {team.map((p) => (
              <div key={p.id} className="bb-mc mb-mc" style={tint(tileColour(p.name))}>
                <span className="bb-face"><Avatar name={p.name} size={40} /></span>
                <b>{p.contact_id === me.contact_id ? "You" : firstName(p.name)}</b><span className="bb-role">{p.role_label}</span>
              </div>
            ))}
          </div>
          {clients[0] && (
            <div className="bb-mc wide mb-mc" style={tint(tileColour(clients[0].name))}>
              <span className="bb-face"><Avatar name={clients[0].name} size={32} /></span>
              <span className="bb-cw"><b>{clients[0].name}</b><span className="bb-mm">{clients[0].role_label}{clients.length > 1 ? ` · +${clients.length - 1} more` : ""}</span></span>
              <span className="bb-role">Client</span>
            </div>
          )}
        </section>
      </div>

      <div className="bb-grid bb-nums">
        <section className="bb-t bb-stat">
          <span className="bb-lbl">Stage</span>
          <span className="bb-num">{b.stage} <small>{at + 1} of {b.stages.length}</small></span>
          <div className="bb-segs" style={{ gridTemplateColumns: `repeat(${b.stages.length},1fr)` }}>{b.stages.map((s, i) => <i key={s} className={i < at ? "d" : i === at ? "n" : ""} title={s} />)}</div>
          <div className="bb-frow"><span className="meta">{next ? `Next: ${next}` : "The last stage"}</span><span className="sp" />
            {next && me.stage && <button className="btn btn-secondary btn-sm" onClick={() => act(() => api.updateBoard(b.id, { stage: next }), `Moved to ${next}.`)}>Move to {next}<Icon name="arrow" size={13} /></button>}</div>
        </section>
        <section className="bb-t bb-stat bb-s3">
          <span className="bb-lbl">Next meeting</span>
          <span className="bb-num">{m ? (m.start ? clock(toMin(m.start)) : "No time yet") : "None"}</span>
          <span className="meta bb-1l">{m ? `${m.title} · ${m.day === b.today ? "today" : dayLabel(m.day)} · ${m.minutes} min` : "Nothing is planned for this board"}</span>
          <div className="bb-frow"><span className="sp" />
            {m?.status === "booked" && m.meet_link ? <a className="btn btn-secondary btn-sm" href={m.meet_link} target="_blank" rel="noreferrer"><Icon name="video" size={14} />Join</a>
              : m ? <span className="pill warn">Waiting to be confirmed</span>
              : me.schedule ? <button className="btn btn-secondary btn-sm" onClick={() => setMeet(true)}><Icon name="video" size={14} />{me.book ? "Schedule a Meet" : "Ask for a meeting"}</button>
              : <span className="meta">An admin or lead plans meetings</span>}
          </div>
        </section>
        <section className="bb-t bb-stat bb-s2">
          <span className="bb-lbl">{me.all_tasks ? "Open tasks" : "Your open tasks"}</span>
          <span className="bb-num">{open.length}</span>
          <span className={`meta bb-1l ${late ? "late" : ""}`}>{late ? `${late} overdue` : dueToday ? `${dueToday} due today` : "nothing due today"}</span>
          <div className="bb-frow"><span className="meta">{b.items.length - open.length} done</span></div>
        </section>
        <section className="bb-t bb-stat bb-s3">
          <span className="bb-lbl">{me.private ? "Proposed value" : "Your role here"}</span>
          <span className="bb-num">{me.private ? b.props.value || "Not set" : me.role_label}</span>
          <span className="meta mb-can">{me.private ? "quoted or agreed" : can.length ? `You can ${can.join(", ")}.` : "You can read this board."}</span>
        </section>
      </div>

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
            {tab === "overview" && <Overview b={b} me={me} act={act} upcoming={upcoming} onMeet={() => setMeet(true)} load={load} />}
            {tab === "client" && <Client b={b} me={me} />}
            {tab === "people" && <People b={b} me={me} act={act} />}
          </div>
        </div>
      </div>
      {meet && <ScheduleMeet board={b} today={b.today} asks={me.book ? "book" : "ask"} onClose={() => setMeet(false)} onDone={() => { setMeet(false); load(); }} />}
    </div>
  );
}

function Overview({ b, me, act, upcoming, onMeet, load }: { b: BoardFull; me: BoardRights; act: Act; upcoming: BoardFull["meetings"]; onMeet: () => void; load: () => void }) {
  const [task, setTask] = useState({ text: "", assignee: "", due: "" });
  const [update, setUpdate] = useState("");
  const team = b.people.filter((p) => p.kind === "team");
  const open = b.items.filter((i) => !i.done), done = b.items.length - open.length;
  const due = (d: string) => !d ? "No date" : d === b.today ? "Today" : dayLabel(d);
  const add = () => task.text.trim() && act(() => api.addBoardItem(b.id, task.text.trim(), task.assignee, task.due), "Task added.").then(() => setTask({ text: "", assignee: "", due: "" }));
  const log = () => update.trim() && act(() => api.addBoardEntry(b.id, update.trim()), "Logged.").then(() => setUpdate(""));
  return (<>
    <section className="bb-t bb-s8 bb-tasks">
      <div className="bb-th"><h3>{me.all_tasks ? "Tasks" : "Your tasks"}</h3><span className="bb-n">{open.length} open</span><span className="sp" />
        <span className="meta">{done} of {b.items.length} done</span><span className="bb-pbar"><i style={{ width: `${b.items.length ? (done / b.items.length) * 100 : 0}%` }} /></span></div>
      <div className="bb-tlist">
        {b.items.map((it) => (
          <div key={it.id} className={`bb-task${it.done ? " done" : ""}`}>
            <button className="bb-cb" role="checkbox" aria-checked={!!it.done} aria-label={it.text} disabled={!me.task_done}
              onClick={() => act(() => api.updateBoardItem(b.id, it.id, { done: !it.done }))}>{!!it.done && <Icon name="check" size={12} />}</button>
            <span className="bb-tx" title={it.text}>{it.text}</span>
            <span className="bb-asg">{it.assignee_name ? <><Avatar name={it.assignee_name} size={20} />{it.assignee === me.contact_id ? "You" : firstName(it.assignee_name)}</> : <span className="meta">Nobody yet</span>}</span>
            <span className={`bb-due${it.done ? "" : it.due === b.today ? " today" : it.due && it.due < b.today ? " late" : ""}`}>{it.done ? "Done" : due(it.due)}</span>
            {me.add_task ? <button className="btn btn-ghost btn-icon btn-sm bb-rm" aria-label={`Remove ${it.text}`} onClick={() => act(() => api.deleteBoardItem(b.id, it.id))}><Icon name="x" size={13} /></button> : <span />}
          </div>
        ))}
        {b.items.length === 0 && <div className="bb-task"><span /><span className="meta">{me.all_tasks ? "No tasks on this board yet." : "Nothing is assigned to you on this board."}</span></div>}
      </div>
      {me.add_task && (
        <form className="mb-add" onSubmit={(e) => { e.preventDefault(); add(); }}>
          <input className="input" value={task.text} placeholder="Add a task…" aria-label="New task" maxLength={300} onChange={(e) => setTask({ ...task, text: e.target.value })} />
          <select className="select" value={task.assignee} aria-label="For" onChange={(e) => setTask({ ...task, assignee: e.target.value })}>
            <option value="">Nobody yet</option>
            {team.map((p) => <option key={p.id} value={p.contact_id ?? ""}>{p.contact_id === me.contact_id ? "Me" : firstName(p.name)}</option>)}
          </select>
          <input className="input" type="date" min={b.today} value={task.due} aria-label="Due" onChange={(e) => setTask({ ...task, due: e.target.value })} />
          <button className="btn btn-primary" disabled={!task.text.trim()}><Icon name="plus" size={14} />Add</button>
        </form>
      )}
    </section>
    <section className="bb-t">
      <div className="bb-th"><h3>Latest updates</h3><span className="sp" /><span className="bb-n">{b.entries.length}</span></div>
      <div className="bb-ups mb-ups">
        {b.entries.slice(0, 6).map((e) => (
          <div key={e.id} className="bb-up"><span className={`bb-uk ${e.kind}`}><Icon name={ENTRY_ICON[e.kind]} size={13} /></span>
            <div><p>{e.text}</p><span>{e.author || "Donna"} · {stamp(e.at)}</span></div></div>
        ))}
        {b.entries.length === 0 && <p className="meta">Nothing logged yet.</p>}
      </div>
      {me.log && (
        <form className="mb-log" onSubmit={(e) => { e.preventDefault(); log(); }}>
          <input className="input" value={update} placeholder="Log an update for the team…" aria-label="Update" maxLength={2000} onChange={(e) => setUpdate(e.target.value)} />
          <button className="btn btn-primary" disabled={!update.trim()}>Log</button>
        </form>
      )}
    </section>
    <section className="bb-t bb-s6">
      <div className="bb-th"><h3><Icon name="cal" size={15} />Meetings</h3><span className="bb-n">{upcoming.length}</span><span className="sp" />
        {me.schedule && <button className="btn btn-secondary btn-sm" onClick={onMeet}><Icon name="video" size={13} />{me.book ? "Schedule a Meet" : "Ask for a meeting"}</button>}</div>
      {upcoming.length === 0 ? <p className="meta">Nothing is planned. {me.schedule ? (me.book ? "You can book one with the board's team." : "You can ask for one; it waits to be confirmed.") : ""}</p>
        : upcoming.map((x) => <MeetingRow key={x.id} m={x} onChanged={load} readOnly />)}
    </section>
    <section className="bb-t bb-s6">
      <div className="bb-th"><h3>Where things stand</h3></div>
      <p className={`mb-text${b.summary ? "" : " meta"}`}>{b.summary || "No summary written yet."}</p>
    </section>
  </>);
}

function Client({ b, me }: { b: BoardFull; me: BoardRights }) {
  const clients = b.people.filter((p) => p.kind === "client");
  const site = (b.props.website ?? "").trim();
  const link = site && !/\s/.test(site) ? (/^https?:\/\//i.test(site) ? site : `https://${site}`) : "";
  const parts: [string, string, string, string][] = [["About the client", "doc", b.about, "Nothing written about the client yet."], ["What we offer them", "spark", b.offer, "The offer isn't written down yet."]];
  if (me.private) parts.push(["Context to remember", "note", b.context, "No notes yet."]);
  return (<>
    {parts.map(([title, icon, text, none], i) => (
      <section key={title} className={`bb-t bb-brief ${i === 0 || (!me.private && i === 1) ? "bb-s8" : ""}`}>
        <div className="bb-th"><h3><Icon name={icon} size={15} />{title}</h3></div>
        <p className={`mb-text${text ? "" : " meta"}`}>{text || none}</p>
      </section>
    ))}
    <section className="bb-t bb-facts">
      <div className="bb-th"><h3>Key facts</h3></div>
      <div className="bb-flist">
        {FACTS.map(([key, label]) => (
          <div key={key} className="bb-fact"><span className="bb-lbl">{label}</span><span className="mb-fv">{b.props[key] || "—"}</span>
            {key === "website" && link ? <a href={link} target="_blank" rel="noreferrer" aria-label="Open the website" title="Open the website"><Icon name="arrow" size={13} /></a> : <span />}</div>
        ))}
      </div>
      <div className="bb-th bb-sub"><h3>Their people</h3><span className="bb-n">{clients.length}</span></div>
      <div className="bb-cpeople">
        {clients.map((p) => (
          <div key={p.id} className="bb-cp mb-cp"><Avatar name={p.name} size={30} />
            <span className="bb-cw"><b>{p.name}</b><span className="meta bb-1l">{[p.role_label, p.email].filter(Boolean).join(" · ")}</span></span></div>
        ))}
        {clients.length === 0 && <p className="meta">Nobody from the client is on this board yet.</p>}
      </div>
    </section>
  </>);
}

function People({ b, me, act }: { b: BoardFull; me: BoardRights; act: Act }) {
  const toast = useToast();
  const team = b.people.filter((p) => p.kind === "team"), clients = b.people.filter((p) => p.kind === "client");
  const [pick, setPick] = useState("");
  const others = b.team ?? [];
  const ask = async () => {
    try {
      const r = await api.askBoard(b.id);
      toast(r.asked.length ? `Asked ${r.asked.map(firstName).join(", ")} when they are free.` : `Nobody was asked. ${r.skipped.join("; ")}`, r.asked.length ? "ok" : "warn");
    } catch (e) { toast((e as Error).message, "err"); }
  };
  return (<>
    <section className="bb-t bb-s6">
      <div className="bb-th"><h3>The team on this board</h3><span className="bb-n">{team.length}</span><span className="sp" />
        {me.ask && <button className="btn btn-secondary btn-sm" onClick={ask}><Icon name="send" size={13} />Ask when they're free</button>}</div>
      <div className="bb-cpeople">
        {team.map((p) => (
          <div key={p.id} className="bb-cp mb-cp"><Avatar name={p.name} size={30} />
            <span className="bb-cw"><b>{p.name}{p.contact_id === me.contact_id ? " (you)" : ""}</b><span className="meta bb-1l">{[p.role_label, p.title].filter(Boolean).join(" · ")}</span></span></div>
        ))}
      </div>
      {me.add_member && (
        <form className="mb-log" onSubmit={(e) => { e.preventDefault(); if (pick) act(() => api.addBoardPerson(b.id, { contact_id: pick, role: "member" }), "Added to the board.").then(() => setPick("")); }}>
          <select className="select" value={pick} aria-label="Add a team member" onChange={(e) => setPick(e.target.value)}>
            <option value="">{others.length ? "Add someone from the team…" : "Everyone on the team is already here"}</option>
            {others.map((t) => <option key={t.contact_id} value={t.contact_id}>{t.name}{t.title ? ` · ${t.title}` : ""}</option>)}
          </select>
          <button className="btn btn-primary" disabled={!pick}>Add</button>
        </form>
      )}
      {me.daily_ask && (
        <label className="mb-ask"><span><b>Evening ask</b><span className="meta">Donna asks this board's team each evening when they are free the next day.</span></span>
          <input className="input" type="time" key={b.ask_time} defaultValue={b.ask_time} aria-label="Evening ask time"
            onBlur={(e) => e.target.value !== b.ask_time && act(() => api.updateBoard(b.id, { ask_time: e.target.value }), e.target.value ? "Saved." : "The evening ask is off.")} /></label>
      )}
    </section>
    <section className="bb-t bb-s6">
      <div className="bb-th"><h3>The client's people</h3><span className="bb-n">{clients.length}</span></div>
      <div className="bb-cpeople">
        {clients.map((p) => (
          <div key={p.id} className="bb-cp mb-cp"><Avatar name={p.name} size={30} />
            <span className="bb-cw"><b>{p.name}</b><span className="meta bb-1l">{[p.role_label, p.email].filter(Boolean).join(" · ")}</span></span></div>
        ))}
        {clients.length === 0 && <p className="meta">Nobody from the client is on this board yet.</p>}
      </div>
      <p className="meta bb-foot">Donna never messages the client's people. They only get calendar invites by email.</p>
    </section>
  </>);
}
