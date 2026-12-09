import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { api, type Approval, type Channel, type ChannelMessage, type Clash, type ContactRequest, type InboxConversation, type RequestStatus } from "../api";
import { Icon } from "../icons";
import { initialOf, tileColour } from "./Contacts";
import { when } from "./Sidebar";
import { timeAgo, useToast } from "./ui";

/* ------------------------------------------------------------------ labels */
const MODE_LABEL: Record<string, string> = { disabled: "Disabled", suggest: "Suggest", auto: "Auto reply", human_first: "Human first" };
const Pill = ({ map, s }: { map: Record<string, [string, string]>; s: string }) => {
  const [cls, label] = map[s] ?? ["off", s];
  return <span className={`pill ${cls}`}>{label}</span>;
};
/** Pictures and documents Donna made for a contact (sent, or attached to a drafted reply); each opens in a new tab. */
const SentPictures = ({ names }: { names: string[] }) => (
  <div className="b-pics">
    {names.map((n) => n.startsWith("doc_") ? (
      <a key={n} className="b-doc" href={`/api/v1/files/${n}`} target="_blank" rel="noopener noreferrer" title="Open">
        <Icon name="file" size={16} /><span>{n.replace(/^doc_[0-9a-f]{12}-?/, "") || n}</span>
      </a>
    ) : (
      <a key={n} href={`/api/v1/images/${n}`} target="_blank" rel="noopener noreferrer" title="Open full size">
        <img src={`/api/v1/images/${n}`} alt="Picture Donna made" width={160} height={160} loading="lazy" />
      </a>
    ))}
  </div>
);
const chanLabel = (id: string) => (id === "whatsapp" ? "WhatsApp" : id === "telegram" ? "Telegram" : id);
const until = (t: number) => {
  const m = Math.round((t - Date.now() / 1000) / 60);
  return m <= 0 ? "expired" : m < 60 ? `${m} min left` : `${Math.round(m / 60)} h left`;
};

type Tab = "requests" | "chats";

export default function InboxPage({ onCounts }: { onCounts: () => void }) {
  const [tab, setTab] = useState<Tab>("requests");
  const [channels, setChannels] = useState<Channel[]>([]);
  useEffect(() => { api.channels().then(setChannels).catch(() => {}); }, []);
  const connected = channels.filter((c) => c.enabled);
  const tabs: [Tab, string][] = [["requests", "Requests"], ["chats", "Conversations"]];
  const idx = tabs.findIndex(([t]) => t === tab);

  return (
    <div className="page">
      <div className="phead">
        <div>
          <span className="eyebrow"><span className="sq">■</span> Channels // inbox</span>
          <h1>Inbox</h1>
          <p>What people asked Donna for on WhatsApp and Telegram, and the conversations themselves.</p>
        </div>
      </div>
      {connected.length === 0 && (
        <div className="card sched-health" role="status">
          <Icon name="plug" />
          <div className="grow"><b>No messaging channel is connected.</b>
            <span className="help">Connect WhatsApp or Telegram under Connections → Messaging channels.</span></div>
        </div>
      )}
      <div className="seg inbox-tabs" role="tablist" aria-label="Inbox sections">
        <span className="ind" aria-hidden="true" style={{ width: "calc(50% - 3px)", transform: `translateX(${idx * 100}%)`, left: 3 }} />
        {tabs.map(([t, label]) => <button key={t} role="tab" aria-selected={tab === t} aria-checked={tab === t} onClick={() => setTab(t)}>{label}</button>)}
      </div>
      {tab === "requests" && <><Waiting onCounts={onCounts} /><Requests channels={channels} onCounts={onCounts} /></>}
      {tab === "chats" && <Conversations channels={channels} onCounts={onCounts} />}
    </div>
  );
}

/* ------------------------------------------------------------------ conversations */
function Conversations({ channels, onCounts }: { channels: Channel[]; onCounts: () => void }) {
  const toast = useToast();
  const [items, setItems] = useState<InboxConversation[] | null>(null);
  const [filter, setFilter] = useState({ channel_id: "", status: "active", q: "" });
  const [active, setActive] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setItems(await api.inbox(filter)); } catch (e) { toast((e as Error).message, "err"); }
  }, [filter, toast]);
  useEffect(() => {
    const t = setTimeout(load, filter.q ? 250 : 0);
    const poll = setInterval(() => { if (!document.hidden) load(); }, 10000);
    return () => { clearTimeout(t); clearInterval(poll); };
  }, [load, filter.q]);
  const current = items?.find((c) => c.id === active) ?? null;

  // The conversations look like WhatsApp (styles: wa.css, scoped to .wa); the rest of the app keeps its own theme.
  return (
    <div className="inbox wa">
      <aside className="wa-list">
        <div className="wa-list-head">
          <label className="wa-search"><Icon name="search" size={14} />
            <input placeholder="Search name or text" value={filter.q} aria-label="Search conversations" onChange={(e) => setFilter({ ...filter, q: e.target.value })} /></label>
          <div className="wa-chips">
            {([["active", "Active"], ["archived", "Archived"], ["any", "All"]] as const).map(([id, label]) => (
              <button key={id} aria-pressed={filter.status === id} onClick={() => setFilter({ ...filter, status: id })}>{label}</button>
            ))}
            {channels.length > 1 && (
              <select aria-label="Channel" value={filter.channel_id} onChange={(e) => setFilter({ ...filter, channel_id: e.target.value })}>
                <option value="">All channels</option>
                {channels.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
              </select>
            )}
          </div>
        </div>
        <div className="wa-rows">
          {items === null ? <p className="wa-note">Loading…</p> : items.length === 0 ? (
            <p className="wa-note">No conversations yet. When someone messages your WhatsApp or Telegram, it shows up here.</p>
          ) : items.map((c) => (
            <button key={c.id} className={`wa-row${c.id === active ? " on" : ""}`} onClick={() => setActive(c.id)}>
              <span className="wa-av" style={{ background: tileColour(c.contact_name) }} aria-hidden="true">{initialOf(c.contact_name)}</span>
              <span className="wa-row-main">
                <span className="wa-row-top">
                  <b>{c.contact_name}{c.contact_is_owner && <i>you</i>}</b>
                  <time className={c.unread > 0 ? "new" : ""}>{c.last_message_at ? when(c.last_message_at) : ""}</time>
                </span>
                <span className="wa-row-bot">
                  <span className="wa-prev">{c.preview || chanLabel(c.channel_id)}</span>
                  {c.failed > 0 && <span className="wa-flag err" title={`${c.failed} failed`}>!</span>}
                  {(c.escalated || c.pending_approvals > 0) && <span className="wa-flag warn" title={c.escalated ? "Left for you" : `${c.pending_approvals} to approve`}>•</span>}
                  {c.unread > 0 && <span className="wa-unread">{c.unread}</span>}
                </span>
                <span className="wa-row-tags">{chanLabel(c.channel_id)}{!c.contact_is_owner && <> · {MODE_LABEL[c.contact_mode]}</>}</span>
              </span>
            </button>
          ))}
        </div>
      </aside>
      {current ? <Thread key={current.id} conv={current} reload={() => { load(); onCounts(); }} onGone={() => { setActive(null); load(); }} />
        : <div className="wa-chat wa-none"><Icon name="whatsapp" size={34} /><b>Pick a conversation</b><p>Messages people send to your WhatsApp and Telegram, and what Donna answered.</p></div>}
    </div>
  );
}

const hhmm = (t: number) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const dayOf = (t: number) => {
  const d = new Date(t * 1000);
  const days = Math.floor((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86400000);
  return days <= 0 ? "Today" : days === 1 ? "Yesterday" : d.toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" });
};
/** What happened to a message, the WhatsApp way: ticks for the ones sent, a short note for the ones left alone. */
const IN_NOTE: Record<string, [string, string]> = {
  processing: ["", "Donna is thinking"], drafted: ["warn", "draft waiting"], escalated: ["warn", "left for you"], ignored: ["", "not answered"], failed: ["err", "failed"],
};
const TICKS: Record<string, [string, string, string]> = {  // class, mark, label
  queued: ["", "◷", "Sending"], sent: ["", "✓", "Sent"], delivered: ["", "✓✓", "Delivered"], read: ["read", "✓✓", "Read"],
  failed: ["err", "!", "Not sent"], unconfirmed: ["warn", "?", "Unconfirmed"],
};

function Thread({ conv, reload, onGone }: { conv: InboxConversation; reload: () => void; onGone: () => void }) {
  const toast = useToast();
  const [msgs, setMsgs] = useState<ChannelMessage[] | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const load = useCallback(async () => {
    try { setMsgs(await api.inboxMessages(conv.id)); } catch (e) { toast((e as Error).message, "err"); }
  }, [conv.id, toast]);
  useEffect(() => {
    load().then(reload);
    const t = setInterval(() => { if (!document.hidden) load(); }, 5000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs?.length]);

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try { await fn(); toast(ok); } catch (e) { toast((e as Error).message, "err"); }
    setBusy(false);
    load();
    reload();
  };
  const send = () => act(async () => { await api.inboxSend(conv.id, text); setText(""); }, "Sent.");

  return (
    <section className="wa-chat">
      <header className="wa-head">
        <span className="wa-av" style={{ background: tileColour(conv.contact_name) }} aria-hidden="true">{initialOf(conv.contact_name)}</span>
        <div className="grow">
          <b>{conv.contact_name}</b>
          <span>{chanLabel(conv.channel_id)}{!conv.contact_is_owner && <> · {MODE_LABEL[conv.contact_mode]}</>} · {conv.external_chat_id}</span>
        </div>
        <button className="wa-btn" disabled={busy} onClick={() => act(() => api.inboxSummarize(conv.id), "Summary updated.")}><Icon name="brain" />Summarize</button>
        <button className="wa-btn" disabled={busy} onClick={() => act(() => api.inboxArchive(conv.id, conv.status !== "archived"),
          conv.status === "archived" ? "Moved back to active." : "Archived.")}>{conv.status === "archived" ? "Unarchive" : "Archive"}</button>
        {confirmDelete ? (<>
          <button className="wa-btn" onClick={() => setConfirmDelete(false)}>Keep</button>
          <button className="wa-btn danger" onClick={async () => { await api.inboxDelete(conv.id); toast("Deleted."); onGone(); }}>Delete</button>
        </>) : <button className="wa-btn icon" aria-label="Delete conversation" onClick={() => setConfirmDelete(true)}><Icon name="trash" /></button>}
      </header>
      <div className="wa-msgs">
        {conv.summary && <details className="wa-system"><summary>Summary of earlier messages</summary><pre>{conv.summary}</pre></details>}
        {msgs === null ? <p className="wa-note">Loading…</p> : msgs.map((m, i) => {
          const incoming = m.direction === "in";
          const prev = msgs[i - 1];
          const newDay = !prev || dayOf(prev.created_at) !== dayOf(m.created_at);
          const first = newDay || prev.direction !== m.direction || prev.author !== m.author;
          const note = incoming ? IN_NOTE[m.status] : undefined;
          const tick = incoming ? undefined : TICKS[m.status];
          const files = m.attachments.flatMap((a) => (a.file ? [a.file] : []));
          return (
            <Fragment key={m.id}>
              {newDay && <div className="wa-day"><span>{dayOf(m.created_at)}</span></div>}
              <div className={`wa-b ${incoming ? "in" : "out"}${first ? " tail" : ""}${m.status === "failed" ? " failed" : ""}`}>
                {!incoming && first && <span className={`wa-by ${m.author === "owner" ? "me" : ""}`}>{m.author === "owner" ? "You" : "Donna"}</span>}
                {files.length > 0 ? <SentPictures names={files} />
                  : <span className="wa-text">{m.content || <i>{m.message_type !== "text" ? m.message_type : "no text"}</i>}</span>}
                <span className="wa-foot">
                  {m.message_type !== "text" && m.content && <i>{m.message_type}</i>}
                  {note && <i className={note[0]}>{note[1]}</i>}
                  <time>{hhmm(m.created_at)}</time>
                  {tick && <span className={`wa-tick ${tick[0]}`} title={tick[2]} aria-label={tick[2]}>{tick[1]}</span>}
                </span>
                {(m.error || (m.event_status === "failed" && m.event_result)) && (
                  <span className="wa-err">
                    <span>{m.error || m.event_result}</span>
                    {m.event_id && m.event_status === "failed" && <button className="wa-btn" onClick={() => act(() => api.retryEvent(m.event_id!), "Retrying…")}>Retry</button>}
                  </span>
                )}
              </div>
            </Fragment>
          );
        })}
        <div ref={end} />
      </div>
      <div className="wa-compose">
        <textarea rows={1} value={text} aria-label={`Reply to ${conv.contact_name}`} placeholder={`Type a message to ${conv.contact_name} (sent as you, not Donna)`}
          onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && text.trim() && !busy) { e.preventDefault(); send(); } }} />
        <button className="wa-send" disabled={!text.trim() || busy} onClick={send} aria-label="Send"><Icon name="sent" size={18} /></button>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ requests */
const REQ_PILL: Record<string, [string, string]> = {
  new: ["live", "New"], information_required: ["proc", "Collecting details"], waiting_for_owner: ["warn", "Waiting for you"],
  approved: ["ok", "Approved"], in_progress: ["proc", "In progress"], completed: ["ok", "Completed"],
  rejected: ["off", "Rejected"], cancelled: ["off", "Cancelled"],
};
const OWNER_STATUSES: [RequestStatus, string][] = [["approved", "Approve"], ["in_progress", "In progress"],
  ["completed", "Completed"], ["rejected", "Reject"], ["cancelled", "Cancel"]];

function Requests({ channels, onCounts }: { channels: Channel[]; onCounts: () => void }) {
  const toast = useToast();
  const [items, setItems] = useState<ContactRequest[] | null>(null);
  const [types, setTypes] = useState<Record<string, string>>({});
  const [filter, setFilter] = useState({ status: "open", type: "", channel_id: "", contact_id: "" });
  const load = useCallback(async () => {
    try { setItems(await api.requests(filter)); } catch (e) { toast((e as Error).message, "err"); }
  }, [filter, toast]);
  useEffect(() => { api.requestTypes().then((r) => setTypes(r.types)).catch(() => {}); }, []);
  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 10000);
    return () => clearInterval(t);
  }, [load]);
  const contactsSeen = [...new Map((items ?? []).filter((r) => r.contact_id).map((r) => [r.contact_id!, r.contact_name ?? "?"])).entries()];

  return (
    <>
      <div className="srow wrap req-filters">
        <select className="select" aria-label="Status" value={filter.status} onChange={(e) => setFilter({ ...filter, status: e.target.value })}>
          <option value="open">Open</option><option value="">All</option>
          {Object.keys(REQ_PILL).map((s) => <option key={s} value={s}>{REQ_PILL[s][1]}</option>)}
        </select>
        <select className="select" aria-label="Type" value={filter.type} onChange={(e) => setFilter({ ...filter, type: e.target.value })}>
          <option value="">All types</option>{Object.entries(types).map(([t, l]) => <option key={t} value={t}>{l}</option>)}
        </select>
        <select className="select" aria-label="Channel" value={filter.channel_id} onChange={(e) => setFilter({ ...filter, channel_id: e.target.value })}>
          <option value="">All channels</option>{channels.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
        <select className="select" aria-label="Contact" value={filter.contact_id} onChange={(e) => setFilter({ ...filter, contact_id: e.target.value })}>
          <option value="">All contacts</option>{contactsSeen.map(([id, n]) => <option key={id} value={id}>{n}</option>)}
        </select>
      </div>
      {items === null ? <span className="meta">Loading…</span> : items.length === 0 ? (
        <div className="card tasks-empty"><Icon name="chat" size={20} /><p>No requests here. When someone asks Donna for a callback, a
          meeting or sends an enquiry, she records it here with the details and tells you.</p></div>
      ) : (
        <div className="tlist">{items.map((r) => <RequestRow key={r.id} r={r} reload={() => { load(); onCounts(); }} />)}</div>
      )}
    </>
  );
}

function RequestRow({ r, reload }: { r: ContactRequest; reload: () => void }) {
  const toast = useToast();
  const [outcome, setOutcome] = useState(r.outcome);
  const [notify, setNotify] = useState(false);  // Donna tells the contact only when you tick it
  const [busy, setBusy] = useState(false);
  const open = !["completed", "rejected", "cancelled"].includes(r.status);
  const set = async (status: RequestStatus) => {
    setBusy(true);
    try {
      const res = await api.updateRequest(r.id, { status, outcome, notify_contact: notify });
      toast(`${r.code}: ${REQ_PILL[status][1]}.${notify ? (res.contact_informed ? ` Donna told ${r.contact_name}.` : " Couldn't message them.") : ""}`,
        notify && !res.contact_informed ? "warn" : "ok");
    } catch (e) {
      toast((e as Error).message, "err");
    }
    setBusy(false);
    reload();
  };
  return (
    <article className={`card trow req-row u-${r.urgency}`}>
      <div className="trow-main">
        <span className="cc-ic"><Icon name={r.type === "callback" ? "send" : r.type === "meeting" ? "cal" : "chat"} size={16} /></span>
        <div className="trow-title">
          <b>{r.type_label} · {r.contact_name ?? "Unknown"}</b>
          <span className="meta">{r.summary} · {chanLabel(r.channel_id)} · {timeAgo(r.created_at)} · <span className="mono">{r.code}</span></span>
        </div>
        {r.urgency !== "normal" && <span className={`pill ${r.urgency === "urgent" || r.urgency === "high" ? "err" : "off"}`}>{r.urgency}</span>}
        <Pill map={REQ_PILL} s={r.status} />
      </div>
      {(Object.keys(r.details).length > 0 || r.missing) && (
        <div className="kv req-details">
          {Object.entries(r.details).map(([k, v]) => <div key={k}><span className="meta">{k.replace(/_/g, " ")}</span><span>{v}</span></div>)}
          {r.missing && <div><span className="meta">still asking</span><span className="st-warn">{r.missing}</span></div>}
        </div>
      )}
      {r.type === "meeting" && (open || (!!r.event_id && r.status === "completed")) && <BookMeeting r={r} outcome={outcome} notify={notify} reload={reload} />}
      {open ? (<>
        <input className="input" placeholder="Outcome or note for them (optional), e.g. I'll call you at 6 PM" value={outcome}
          onChange={(e) => setOutcome(e.target.value)} aria-label="Outcome" />
        <div className="trow-actions">
          {OWNER_STATUSES.map(([s, label]) => (
            <button key={s} className={`btn btn-sm ${s === "completed" || s === "approved" ? "btn-primary" : "btn-ghost"}`} disabled={busy}
              onClick={() => set(s)}>{label}</button>
          ))}
          <span className="grow" />
          <label className="chk"><input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} />
            Also tell {r.contact_name ?? "them"}</label>
        </div>
      </>) : r.outcome && <p className="help"><b>Outcome:</b> {r.outcome}</p>}
    </article>
  );
}

/** "YYYY-MM-DDTHH:MM" (local wall-clock) plus minutes. */
function addMinutes(local: string, minutes: number): string {
  const [d, t] = local.split("T");
  const [y, mo, da] = d.split("-").map(Number);
  const [h, mi] = t.split(":").map(Number);
  const x = new Date(y, mo - 1, da, h, mi + minutes);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${x.getFullYear()}-${p(x.getMonth() + 1)}-${p(x.getDate())}T${p(x.getHours())}:${p(x.getMinutes())}`;
}

/** "2026-11-22T19:00" → "Sun 22 Nov, 7:00 PM" (local wall-clock, as said to the contact). */
function human(local: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(local);
  if (!m) return local;
  const d = new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]);
  return d.toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

/** Book a meeting request, or move it when it's already booked (same event, same Meet link). Donna then sends the
 * contact the exact time and link as the calendar saved them. Prefilled only from the exact time they asked for:
 * no guessed default, and a time that differs from their request needs a second, deliberate click. */
function BookMeeting({ r, outcome, notify, reload }: { r: ContactRequest; outcome: string; notify: boolean; reload: () => void }) {
  const toast = useToast();
  const asked = r.details.start || Object.values(r.details).join(" ").match(/\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/)?.[0] || "";
  const booked = !!r.event_id;
  const [start, setStart] = useState(asked);
  const [minutes, setMinutes] = useState(Number(r.details.duration_minutes) || 30);
  const [title, setTitle] = useState(r.details.topic ? `${r.details.topic} · ${r.contact_name ?? "contact"}` : `Meeting with ${r.contact_name ?? "contact"}`);
  const [clash, setClash] = useState<Clash | null>(null);
  useEffect(() => {  // is your calendar free at the time they confirmed? (free/busy only)
    if (!asked || booked) return;
    api.requestClash(r.id).then(setClash).catch(() => setClash(null));
  }, [r.id, asked, booked]);
  const [meet, setMeet] = useState(true);
  const [busy, setBusy] = useState(false);
  const [confirmDiff, setConfirmDiff] = useState(false);
  const differs = !!asked && !!start && start.slice(0, 16) !== asked.slice(0, 16);
  const book = async () => {
    if (differs && !confirmDiff) { setConfirmDiff(true); return; }
    setBusy(true);
    try {
      const res = await api.updateRequest(r.id, { status: "completed", outcome, notify_contact: notify,
        book: { start, end: addMinutes(start, minutes), title, add_meet: meet } });
      const at = res.booked ? human(res.booked.start) : human(start);
      toast(`${res.booked?.moved ? "Moved to" : "Booked for"} ${at}${res.booked?.meet ? " (Meet link included)" : ""}.`
        + (notify ? (res.contact_informed ? ` Donna told ${r.contact_name}.` : " Couldn't message them.") : ""),
        notify && !res.contact_informed ? "warn" : "ok");
      reload();
    } catch (e) {
      toast((e as Error).message, "err");
    }
    setBusy(false);
    setConfirmDiff(false);
  };
  return (
    <div className="book-box">
      <span className="label">{booked ? "Move the booked meeting" : "Book it on your calendar"}</span>
      <span className="help">
        {booked && <>Booked now: <b>{human(r.event_start)}</b>{r.meet_link ? " · same Meet link is kept" : ""}. </>}
        {asked ? <>{r.contact_name} asked for <b>{human(asked)}</b>.</> : <>{r.contact_name} didn't give an exact time: pick one.</>}
      </span>
      {clash?.checked && <span className={`clash${clash.free ? "" : " bad"}`}><Icon name={clash.free ? "check" : "alert"} size={14} />{clash.detail}</span>}
      {r.details.email && <span className="help">The calendar invite goes to <b>{r.details.email}</b> too.</span>}
      <div className="srow wrap">
        <input className="input" aria-label="Title" value={title} onChange={(e) => setTitle(e.target.value)} />
        <input className="input mono" type="datetime-local" aria-label="Start" value={start}
          onChange={(e) => { setStart(e.target.value); setConfirmDiff(false); }} />
        <select className="select" aria-label="Duration" value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
          {[15, 30, 45, 60, 90].map((m) => <option key={m} value={m}>{m} min</option>)}</select>
        {!booked && <label className="chk"><input type="checkbox" checked={meet} onChange={(e) => setMeet(e.target.checked)} />Google Meet link</label>}
        <button className={`btn btn-sm ${confirmDiff ? "btn-danger" : "btn-primary"}`} disabled={busy || !start} onClick={book}><Icon name="cal" />
          {confirmDiff ? `Yes, ${human(start)}` : booked ? (notify ? `Move & tell ${r.contact_name ?? "them"}` : "Move")
            : (notify ? `Book & tell ${r.contact_name ?? "them"}` : "Book")}</button>
      </div>
      {start && <span className="help">{booked ? "Will move to" : "Will book"} <b>{human(start)}</b> to {human(addMinutes(start, minutes)).split(", ").pop()}.</span>}
      {differs && <span className="help st-warn">That's not the time {r.contact_name} asked for ({human(asked)}).
        {confirmDiff ? " Click again to book it anyway." : ""}</span>}
    </div>
  );
}

/* ------------------------------------------------------------------ actions waiting for the owner's OK
   There is no Approvals tab: an action that can't run without you shows here, above the requests, until you
   decide (or it expires). Nothing shows when nothing is waiting. */
function Waiting({ onCounts }: { onCounts: () => void }) {
  const toast = useToast();
  const [items, setItems] = useState<Approval[] | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setItems(await api.approvals()); } catch (e) { toast((e as Error).message, "err"); }
  }, [toast]);
  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 10000);
    return () => clearInterval(t);
  }, [load]);

  const decide = async (a: Approval, ok: boolean) => {
    setBusy(a.id);
    try {
      const r = ok ? await api.approve(a.id, a.kind === "reply" ? edits[a.id] : undefined) : await api.reject(a.id);
      toast(ok ? (r.status === "executed" ? `Done: ${r.result.slice(0, 120) || a.description}` : `Couldn't do it: ${r.result}`) : "Rejected.",
        ok && r.status !== "executed" ? "err" : "ok");
    } catch (e) {
      toast((e as Error).message, "err");
    }
    setBusy(null);
    load();
    onCounts();
  };
  const pending = (items ?? []).filter((a) => a.status === "pending");
  if (!pending.length) return null;

  return (
    <>
      <div className="sec-h"><h2>Needs your OK</h2><span className="meta">{pending.length}</span></div>
      {(
        <div className="tlist">
          {pending.map((a) => (
            <article key={a.id} className="card trow approval-row">
              <div className="trow-main">
                <span className="cc-ic"><Icon name={a.kind === "reply" ? "chat" : "bolt"} size={16} /></span>
                <div className="trow-title">
                  <b>{a.kind === "reply" ? `Reply to ${a.contact_name ?? "contact"}` : a.description}</b>
                  <span className="meta">{a.audience === "owner" ? "You asked" : `${a.contact_name ?? "A contact"} asked`} on {chanLabel(a.channel_id)}
                    {" · "}{timeAgo(a.created_at)} · code <span className="mono">{a.id}</span></span>
                </div>
                <span className="pill warn">{until(a.expires_at)}</span>
              </div>
              {a.kind === "reply" ? (
                <>
                  <textarea className="input textarea" rows={3} aria-label="Reply text" value={edits[a.id] ?? String(a.args.text ?? "")}
                    onChange={(e) => setEdits({ ...edits, [a.id]: e.target.value })} />
                  {Array.isArray(a.args.images) && a.args.images.length > 0 && <SentPictures names={a.args.images.map(String)} />}
                </>
              ) : (
                <pre className="approval-args">{JSON.stringify(a.args, null, 2)}</pre>
              )}
              <div className="trow-actions">
                <button className="btn btn-primary btn-sm" disabled={busy === a.id} onClick={() => decide(a, true)}>
                  <Icon name="check" />{a.kind === "reply" ? (edits[a.id] !== undefined ? "Send edited reply" : "Send reply") : "Approve and run"}</button>
                <button className="btn btn-ghost btn-sm" disabled={busy === a.id} onClick={() => decide(a, false)}>Reject</button>
              </div>
            </article>
          ))}
        </div>
      )}
    </>
  );
}
