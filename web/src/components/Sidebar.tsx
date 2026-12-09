import { useEffect, useRef, useState } from "react";
import type { Conversation, Usage } from "../api";
import { DonnaOrb, Icon } from "../icons";
import { timeAgo } from "./ui";

export type View = "chat" | "inbox" | "contacts" | "tasks" | "boards" | "team" | "connections" | "settings";

/** The apps: icon-only buttons in the dock under the chat box (App.tsx `AppDock`). */
export const APPS: { id: View; icon: string; label: string }[] = [
  { id: "chat", icon: "chat", label: "Chat" }, { id: "inbox", icon: "inbox", label: "Inbox" },
  { id: "contacts", icon: "users", label: "Contacts" }, { id: "tasks", icon: "tasks", label: "Tasks" },
  { id: "boards", icon: "board", label: "Client boards" }, { id: "team", icon: "team", label: "Team" },
  { id: "connections", icon: "plug", label: "Connections" }, { id: "settings", icon: "sliders", label: "Settings" },
];

interface Props {
  view: View;
  status: [string, string];          // [tone, label] from the real /health result
  conversations: Conversation[];
  activeId: string | null;
  runningId: string | null;
  query: string;
  usage: Usage | null;
  searchRef: React.RefObject<HTMLInputElement>;
  onQuery: (q: string) => void;
  onOpen: (id: string) => void;
  onNew: () => void;
  onHome: () => void;
  onPin: (c: Conversation) => void;
  onRename: (c: Conversation, title: string) => void;
  onDelete: (c: Conversation) => void;
  onCollapse: () => void;
  statusCard?: React.ReactNode;     // your availability (components/Availability.tsx)
}

/** WhatsApp-style time for the chat list: today's time, "Yesterday", a weekday this week, else the date. */
export function when(t: number): string {
  const d = new Date(t * 1000);
  const days = Math.floor((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86400000);
  if (days <= 0) return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (days === 1) return "Yesterday";
  if (days < 7) return d.toLocaleDateString([], { weekday: "short" });
  return d.toLocaleDateString([], { day: "numeric", month: "short" });
}

export default function Sidebar(p: Props) {
  const [editing, setEditing] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  // One flat list, newest first (pinned chats keep their place at the top, marked with a pin).
  const chats = [...p.conversations].sort((a, b) => Number(b.pinned) - Number(a.pinned) || b.updated_at - a.updated_at);
  const req = p.usage?.requests ?? 0;

  return (
    <aside className="side" aria-label="Navigation and conversations">
      <div className="s-top">
        <a className="brand" href="#" aria-label="Donna home" onClick={(e) => { e.preventDefault(); p.onHome(); }}
          title={`${p.status[1]} · ${req.toLocaleString()} of 1,000 requests today · ${(p.usage?.tokens ?? 0).toLocaleString()} tokens`}>
          <span className="logo"><DonnaOrb size={26} /><span className={`dot ${p.status[0]}`} /></span>
          <span className="word"><b>Donna</b><small>Workspace · {p.status[1]}</small></span>
        </a>
        <button className="icon-btn s-collapse" onClick={p.onCollapse} aria-label="Collapse sidebar" title="Collapse sidebar"><Icon name="panel" size={17} /></button>
      </div>
      <button className="newchat" onClick={p.onNew}><Icon name="newchat" size={16} /><span className="lb">New chat</span></button>
      <div className="search">
        <Icon name="search" size={15} />
        <label className="sr" htmlFor="conv-search">Search conversations</label>
        <input ref={p.searchRef} id="conv-search" type="search" placeholder="Search" autoComplete="off" value={p.query} onChange={(e) => p.onQuery(e.target.value)} />
      </div>

      <div className="convs" aria-label="Chats">
        {!chats.length && (
          <div className="conv-empty">{p.query ? `No chats match “${p.query}”` : "No chats yet"}</div>
        )}
        {chats.map((c) => (
          <ConvItem key={c.id} c={c} active={c.id === p.activeId && p.view === "chat"} running={c.id === p.runningId}
            editing={editing === c.id} deleting={deleting === c.id} snippet={p.query ? c.snippet : ""}
            onOpen={() => p.onOpen(c.id)} onPin={() => p.onPin(c)}
            onStartRename={() => { setDeleting(null); setEditing(c.id); }}
            onRename={(t) => { setEditing(null); if (t && t !== c.title) p.onRename(c, t); }}
            onStartDelete={() => { setEditing(null); setDeleting(c.id); }}
            onDelete={(yes) => { setDeleting(null); if (yes) p.onDelete(c); }} />
        ))}
      </div>

      {p.statusCard}
    </aside>
  );
}

function ConvItem({ c, active, running, editing, deleting, snippet, onOpen, onPin, onStartRename, onRename, onStartDelete, onDelete }: {
  c: Conversation; active: boolean; running: boolean; editing: boolean; deleting: boolean; snippet?: string;
  onOpen: () => void; onPin: () => void; onStartRename: () => void; onRename: (t: string) => void;
  onStartDelete: () => void; onDelete: (yes: boolean) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const keep = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (editing) { input.current?.focus(); input.current?.select(); } }, [editing]);
  useEffect(() => { if (deleting) keep.current?.focus(); }, [deleting]);
  const cls = `conv${active ? " active" : ""}`;

  if (editing) {
    return (
      <div className={cls}><div className="conv-edit">
        <label className="sr" htmlFor={`ren-${c.id}`}>Rename conversation</label>
        <input ref={input} className="input" id={`ren-${c.id}`} defaultValue={c.title}
          onKeyDown={(e) => { if (e.key === "Enter") onRename(e.currentTarget.value.trim()); if (e.key === "Escape") onRename(c.title); }}
          onBlur={(e) => onRename(e.currentTarget.value.trim())} />
      </div></div>
    );
  }
  if (deleting) {
    return (
      <div className={cls}><div className="conv-del">
        <span>Delete this chat?</span>
        <button ref={keep} className="btn btn-ghost btn-sm" onClick={() => onDelete(false)}>Keep</button>
        <button className="btn btn-danger btn-sm" onClick={() => onDelete(true)}>Delete</button>
      </div></div>
    );
  }
  return (
    <div className={cls}>
      <button className="conv-btn" onClick={onOpen} aria-current={active ? "true" : undefined} title={c.snippet ? c.snippet.replace(/[[\]]/g, "") : timeAgo(c.updated_at)}>
        <span className="conv-line">
          <span className="conv-title">{c.title}</span>
          {running ? <span className="conv-run" aria-label="Answering" /> : <span className="conv-when">{when(c.updated_at)}</span>}
        </span>
        {snippet ? <span className="conv-snip">{snippet.replace(/[[\]]/g, "")}</span>
          : c.pinned ? <span className="conv-snip"><Icon name="pin" size={11} /> Pinned</span> : null}
      </button>
      <div className="conv-actions">
        <button className={`icon-btn${c.pinned ? " on" : ""}`} onClick={onPin} aria-pressed={c.pinned} aria-label={`${c.pinned ? "Unpin" : "Pin"} ${c.title}`}><Icon name="pin" size={14} /></button>
        <button className="icon-btn" onClick={onStartRename} aria-label={`Rename ${c.title}`}><Icon name="pen" size={14} /></button>
        <button className="icon-btn" onClick={onStartDelete} aria-label={`Delete ${c.title}`}><Icon name="trash" size={14} /></button>
      </div>
    </div>
  );
}
