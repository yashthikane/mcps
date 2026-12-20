/* Client boards: the gallery and "New board". One board is Board.tsx; the shared pieces are in boardKit.tsx.
   The rules live in donna/boards.py; this only shows and edits. */
import { useCallback, useEffect, useState } from "react";
import { api, type BoardsHome } from "../api";
import { Icon } from "../icons";
import BoardPage from "./Board";
import MemberBoard from "./MemberBoard";
import { COVERS } from "./boardArt";
import { BoardIcon, Cover, dayLabel, MeetingRow, ScheduleMeet } from "./boardKit";
import { Dialog, DialogHead, Result, useToast } from "./ui";

export * from "./boardKit";

/* ------------------------------------------------------------------ the gallery */
export default function BoardsPage({ onTeam, onTasks }: { onTeam: () => void; onTasks: (boardId: string) => void }) {
  const toast = useToast();
  const [home, setHome] = useState<BoardsHome | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [meet, setMeet] = useState(false);
  const load = useCallback(async () => {
    try { setHome(await api.boards()); } catch (e) { toast((e as Error).message, "err"); }
  }, [toast]);
  useEffect(() => { if (!open) load(); }, [open, load]);

  const mine = home?.me?.owner === false;   // a signed-in teammate: their own boards, nothing to create or approve
  if (open) return mine ? <MemberBoard id={open} onBack={() => setOpen(null)} /> : <BoardPage id={open} onBack={() => setOpen(null)} onTeam={onTeam} onTasks={onTasks} />;
  const list = home?.boards ?? [];
  return (
    <div className="page boards">
      <div className="phead">
        <div>
          <h1>Client boards</h1>
          <p>{mine ? "The clients you work on: where the work stands, your tasks, the people and the meetings."
            : "One page per client: where the work stands, who is on it, and its meetings. Your team can read and update a board from WhatsApp."}</p>
        </div>
        {!mine && <div className="quick">
          <button className="btn btn-secondary" disabled={!list.length} onClick={() => setMeet(true)}><Icon name="video" />Schedule a Meet</button>
          <button className="btn btn-primary" onClick={() => setCreating(true)}><Icon name="plus" />New board</button>
        </div>}
      </div>

      {home === null ? <span className="meta">Loading…</span> : (
        <div className="gallery">
          {list.map((b) => (
            <button key={b.id} className="bcard" onClick={() => setOpen(b.id)}>
              <Cover cover={b.cover} className="bc-cover" />
              <div className="bc-body">
                <span className="bc-ic"><BoardIcon name={b.name} icon={b.icon} size={40} /></span>
                <div className="bc-name">{b.name}</div>
                <div className="bc-tag">{b.tagline || home.templates[b.template]?.label || (b.my_role ? `You are ${home.roles[b.my_role] ?? b.my_role} here` : "")}</div>
                <div className="dots" aria-hidden="true">
                  {b.stages.map((s, i) => <span key={s} className={i < b.stages.indexOf(b.stage) ? "d" : s === b.stage ? "n" : ""} />)}
                </div>
                <div className="bc-meta"><Icon name="flag" size={13} />{b.stage} · stage {b.stages.indexOf(b.stage) + 1} of {b.stages.length}</div>
                <div className="bc-meta"><Icon name="cal" size={13} />{b.next_meeting ? `${b.next_meeting.when} · ${b.next_meeting.title}` : "No meeting planned"}</div>
                <div className="bc-foot">
                  <span className="meta">{b.people} {b.people === 1 ? "person" : "people"}</span>
                  <span className="pill off">{b.open_items} open</span>
                </div>
              </div>
            </button>
          ))}
          {!mine && <button className="bcard new" onClick={() => setCreating(true)}><span className="plus"><Icon name="plus" size={18} /></span>New board from a template</button>}
          {mine && list.length === 0 && <div className="bcard new mb-none"><span className="plus"><Icon name="board" size={18} /></span>You aren't on a client board yet. The super admin adds you to one.</div>}
        </div>
      )}

      {home && (
        <div className="two-cards">
          <div className="card">
            <h3>Today · {dayLabel(home.today)}</h3>
            {home.today_meetings.length === 0 ? <p className="meta">No board meetings today.</p>
              : home.today_meetings.map((m) => <MeetingRow key={m.id} m={m} showBoard showDay={false} onChanged={load} readOnly={mine} />)}
          </div>
          <div className="card">
            <h3>{mine ? "Waiting to be confirmed" : "Waiting for your OK"}<span className="sp" /><button className="linkbtn" onClick={onTeam}>Open Team</button></h3>
            {home.waiting.length === 0 ? <p className="meta">{mine ? "Nothing is waiting. A meeting you ask for shows up here until it is confirmed." : "Nothing is waiting. Meetings your team asks for on WhatsApp show up here."}</p>
              : home.waiting.map((m) => <MeetingRow key={m.id} m={m} showBoard onChanged={load} readOnly={mine} />)}
          </div>
        </div>
      )}

      {creating && home && <NewBoard home={home} onClose={() => setCreating(false)} onMade={(id) => { setCreating(false); setOpen(id); }} />}
      {meet && home && <ScheduleMeet boards={list.map((b) => ({ id: b.id, name: b.name }))} today={home.today}
        onClose={() => setMeet(false)} onDone={() => { setMeet(false); load(); }} />}
    </div>
  );
}

function NewBoard({ home, onClose, onMade }: { home: BoardsHome; onClose: () => void; onMade: (id: string) => void }) {
  const covers = COVERS.filter((c) => home.covers.includes(c.id));
  const [f, setF] = useState({ name: "", tagline: "", template: "freelance", cover: `builtin:${covers[home.boards.length % covers.length]?.id ?? "aurora"}` });
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setSaving(true);
    try { onMade((await api.createBoard(f)).id); } catch (e) { setErr((e as Error).message); setSaving(false); }
  };
  return (
    <Dialog open onClose={onClose} labelledBy="nb-title" className="task-dlg">
      <div className="dlg">
        <DialogHead id="nb-title" eyebrow="Client boards" title="New client board" onClose={onClose} />
        <div className="dlg-body">
          <div className="field"><label htmlFor="nb-name">Client or project name</label>
            <input className="input" id="nb-name" autoFocus value={f.name} placeholder="Kaveri Clinics" onChange={(e) => setF({ ...f, name: e.target.value })} /></div>
          <div className="field"><label htmlFor="nb-tag">One line about it</label>
            <input className="input" id="nb-tag" value={f.tagline} placeholder="Appointment booking app and clinic dashboard" onChange={(e) => setF({ ...f, tagline: e.target.value })} /></div>
          <div className="field"><label>Template</label>
            <div className="tpl-list" role="radiogroup" aria-label="Template">
              {Object.entries(home.templates).map(([id, t]) => (
                <button key={id} type="button" role="radio" aria-checked={f.template === id} className="tpl" onClick={() => setF({ ...f, template: id })}>
                  <b>{t.label}</b><small>{t.stages.join(" → ")}</small>
                </button>
              ))}
            </div></div>
          <div className="field"><label>Cover</label>
            <div className="cover-pick" role="radiogroup" aria-label="Cover">
              {covers.map((c) => (
                <button key={c.id} type="button" role="radio" aria-checked={f.cover === `builtin:${c.id}`} aria-label={c.name} title={c.name}
                  onClick={() => setF({ ...f, cover: `builtin:${c.id}` })}><Cover cover={`builtin:${c.id}`} /></button>
              ))}
            </div>
            <span className="help">You can upload your own cover photo and pick a profile picture on the board.</span></div>
          {err && <Result kind="err">{err}</Result>}
        </div>
        <div className="dlg-foot">
          <span className="grow" />
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={!f.name.trim() || saving} onClick={save}>Create board</button>
        </div>
      </div>
    </Dialog>
  );
}
