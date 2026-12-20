// Typed client for the Donna backend (/api/v1) plus the Server-Sent Events reader for chat.

export interface Conversation {
  id: string;
  title: string;
  pinned: boolean;
  created_at: number;
  updated_at: number;
  preview?: string | null;
  snippet?: string;
}

export interface ToolEvent {
  call_id: string;
  name: string;
  server: string;
  args: Record<string, unknown>;
  status: "running" | "done" | "error" | "rejected" | "waiting" | "pending";
  ok: boolean;
  preview: string;
  ms: number;
  approved?: boolean | "auto";
  description?: string;
}

export interface Message {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  tool_events: ToolEvent[];
  created_at: number;
}

export interface ToolInfo {
  name: string;
  description: string;
  confirm: boolean;
  enabled: boolean;
}

export type ConnState = "connected" | "not_set_up" | "needs_auth" | "needs_reauth" | "error" | "off" | "connecting" | "stopped";

export interface Connection {
  id: string;
  kind: "builtin" | "mcp";
  name: string;
  icon: string;
  source: string;
  setup: "google" | "notion" | "images" | "jira" | "pakka" | "mcp" | null;
  state: ConnState;
  auth_state?: ConnState;
  detail: string;
  transport?: string;
  tools: ToolInfo[];
  own?: boolean;   // a teammate's own account (their Gmail, their Notion), not the workspace's
}

/** An image generation model from the backend registry (donna/images.py). `daily` is an estimate. */
export interface JiraProject { key: string; name: string }

export interface ImageModel {
  id: string;
  label: string;
  note: string;
  daily: string;
  seconds: number;  // usual time for one picture
}

export interface Usage {
  date: string;
  requests: number;
  tokens: number;
}

/** plan: read-only, writes a plan · manual: actions wait for approval · auto: actions run without asking */
export type PermissionMode = "plan" | "manual" | "auto";

export interface Settings {
  model: string;
  llm_provider: "groq" | "claude_code";
  claude_model: string;
  timezone: string;
  reasoning_effort: string;
  pixel_grid: boolean;
  reduce_motion: boolean;
  onboarded: boolean;
  permission_mode: PermissionMode;
  image_model: string;
  jira_projects: string[];
  groq_key_set: boolean;
  groq_key_hint: string;
  usage: Usage;
  data_dir: string;
  home: string;
  // messaging channels
  messaging_enabled: boolean;
  require_trigger: boolean;
  trigger_word: string;
  automations_enabled: boolean;
  owner_name: string;
  owner_pronouns: "" | "he" | "she" | "they";
  assistant_profile: string;
  default_language: string;
  default_tone: string;
  contact_rate_per_hour: number;
  global_rate_per_hour: number;
  contact_images_per_day: number;
  approval_ttl_hours: number;
  unknown_contact_action: "ignore" | "notify";
  openwa_url: string;
  owner_channel: string;
  // availability and the away greeting
  greeting_enabled: boolean;
  greeting_mention_trigger: boolean;
  urgent_notify_dnd: boolean;
  urgent_notify_sleeping: boolean;
  calendar_auto_status: boolean;
  sleep_hours: { enabled: boolean; start: string; end: string };
  menu_options: { id: MenuOptionId; enabled: boolean }[];
  meeting_default_minutes: number;
  meeting_hours: { start: string; end: string; days: number[] };
  team_loop_enabled: boolean;
  team_checkin_time: string;
  team_nudge_time: string;
  team_plan_time: string;
  team_brief_time: string;
  team_days: number[];
  team_reminder_minutes: number;
  board_ai_suggestions: boolean;
  board_admins_book: boolean;
}

/* ------------------------------------------------------------------ availability (your status) */
export type StatusMode = "available" | "sleeping" | "working" | "dnd" | "office" | "leave" | "custom" | "meeting";
export type MenuOptionId = "message" | "meeting" | "callback" | "urgent";

export interface EffectiveStatus {
  mode: StatusMode;
  detail: string;
  until: number | null;          // epoch seconds
  source: "manual" | "calendar" | "sleep_hours" | "default";
  emoji: string;
  label: string;
  away: boolean;
  phrase: string;                // "Yashraj is working on … until 6:00 PM", as contacts are told
  until_text: string;            // "until 6:00 PM"
}

export interface Availability {
  status: EffectiveStatus;
  manual: { mode: StatusMode; detail: string; until: number | null; set_at: number };
  modes: { id: StatusMode; emoji: string; label: string }[];
  menu: { id: MenuOptionId; emoji: string; label: string; request: string }[];
}

export interface Clash { checked: boolean; free: boolean | null; detail: string; start?: string; end?: string; minutes?: number }

/* ------------------------------------------------------------------ messaging channels */
export type ChannelStatus = "not_set_up" | "connected" | "qr" | "connecting" | "disconnected" | "error";

export interface Channel {
  id: string;
  type: string;
  label: string;
  display_name: string;
  enabled: boolean;
  paused: boolean;
  status: ChannelStatus;
  account: string;
  credentials: boolean;
  last_error: string;
  last_activity_at: number | null;
  setup?: GatewaySetup;  // WhatsApp only
}

/** The WhatsApp Connect job: install OpenWA (first time) → start it → open the session → QR. */
export interface GatewaySetup {
  phase: "idle" | "checking" | "installing" | "starting" | "connecting" | "qr" | "connected" | "error";
  detail: string;
  error: string;
  busy: boolean;
  log: string[];
  installed: boolean;
  running: boolean;
}

export type ContactMode = "disabled" | "suggest" | "auto" | "human_first";
export type CapLevel = "off" | "on" | "approval";

export interface Identity {
  id: string;
  channel_id: string;
  external_id: string;
  phone: string;
  display_name: string;
}

export interface WorkingHours { days?: number[]; start?: string; end?: string }

export interface PakkaPerson { id: string; name: string; groups: string[] }

export interface Contact {
  id: string;
  display_name: string;
  pakka_person_id?: string;  // who they are in Pakka ('' = matched by name)
  mode: ContactMode;
  is_owner: boolean;
  paused: boolean;
  discovered: boolean;
  language: string;
  tone: string;
  timezone: string;
  working_hours: WorkingHours;
  share_memory: boolean;
  notes: string;
  last_interaction_at: number | null;
  created_at: number;
  identities: Identity[];
  conversations?: number;
  policies?: Record<string, Record<string, CapLevel>>;
  // communication profile
  relationship: "" | "family" | "friend" | "client" | "colleague" | "vendor" | "other";
  relationship_label: string;
  address_as: string;
  script: "" | "latin" | "devanagari";
  formality: "" | "casual" | "neutral" | "formal";
  greeting: string;
  intro_message: string;
  background: string;
  special_instructions: string;
  allowed_requests: string[];
  default_intro?: string;
}

export type RequestStatus = "new" | "information_required" | "waiting_for_owner" | "approved" | "in_progress" | "completed" | "rejected" | "cancelled";

export interface ContactRequest {
  id: number;
  code: string;
  contact_id: string | null;
  contact_name: string | null;
  channel_id: string;
  channel_conversation_id: string | null;
  type: string;
  type_label: string;
  summary: string;
  details: Record<string, string>;
  urgency: "low" | "normal" | "high" | "urgent";
  status: RequestStatus;
  required_action: string;
  missing: string;
  outcome: string;
  owner_notified: boolean;
  created_at: number;
  updated_at: number;
  event_id: string;
  event_start: string;
  event_end: string;
  meet_link: string;
  contact_informed?: boolean;
  booked?: { meet: string; start: string; end: string; moved: boolean };
}

export interface Capability { id: string; label: string; help: string; forced_approval: boolean }

export interface Memory { id: string; scope: "global" | "contact"; contact_id: string | null; content: string; source: string; created_at: number }

export interface InboxConversation {
  id: string;
  channel_id: string;
  contact_id: string;
  contact_name: string;
  contact_mode: ContactMode;
  contact_is_owner: boolean;
  external_chat_id: string;
  conversation_id: string;
  status: "active" | "archived";
  escalated: boolean;
  unread: number;
  summary: string;
  preview: string | null;
  failed: number;
  pending_approvals: number;
  last_message_at: number | null;
}

export interface ChannelMessage {
  id: string;
  event_id: string | null;
  direction: "in" | "out";
  author: "contact" | "donna" | "owner";
  message_type: string;
  content: string;
  attachments: { type: string; file?: string; filename?: string }[];  // file: a picture Donna made (/api/v1/images/…)
  status: string;
  error: string;
  created_at: number;
  event_status: string | null;
  event_result: string | null;
}

export interface Approval {
  id: string;
  kind: "tool" | "reply";
  audience: "owner" | "contact";
  channel_id: string;
  contact_id: string | null;
  contact_name?: string | null;
  channel_conversation_id: string | null;
  tool: string;
  args: Record<string, unknown>;
  description: string;
  status: "pending" | "executing" | "executed" | "failed" | "rejected" | "expired";
  result: string;
  expires_at: number;
  created_at: number;
  decided_at: number | null;
  decided_by: string;
}

export interface InboxCounts { unread: number; escalated: number; failed: number; approvals: number; requests: number }

export interface AuditRecord { id: number; at: number; actor: string; action: string; target: string; outcome: string; detail: Record<string, unknown> }

export interface Health {
  groq: "ok" | "no_key" | "invalid_key" | "unreachable" | "error";
  provider?: "groq" | "claude_code";
  online: boolean;
  usage: Usage;
}

export type TaskType = "reminder" | "ai_task";
export type TaskStatus = "scheduled" | "running" | "completed" | "cancelled" | "failed" | "paused";
export type RecurrenceType = "once" | "interval" | "cron";
export type ExecutionStatus = "pending" | "running" | "succeeded" | "failed" | "skipped" | "missed" | "approval_required";

export interface TaskExecution {
  id: string;
  scheduled_for: string;
  trigger: "schedule" | "manual";
  status: ExecutionStatus;
  attempts: number;
  started_at: string | null;
  completed_at: string | null;
  result: string | null;
  error: string | null;
  conversation_id: string | null;
}

export interface ScheduledTask {
  id: string;
  title: string;
  description: string | null;
  type: TaskType;
  status: TaskStatus;
  run_at: string | null;
  timezone: string;
  recurrence_type: RecurrenceType;
  recurrence_rule: string | null;
  message: string;
  prompt: string;
  conversation_id: string | null;
  notification_channels: string[];
  permission_mode: PermissionMode;
  deliver_contact_id: string | null;
  board_id: string | null;   // the client board it belongs to
  last_run_at: string | null;
  next_run_at: string | null;
  last_status?: ExecutionStatus | null;
  last_result?: string | null;
  last_error?: string | null;
  executions?: TaskExecution[];
  warning?: string | null;
  mine?: boolean;   // for a signed-in teammate: their own reminder (they may change it); otherwise read-only
}

/** Create/edit body. run_at is local time without an offset (read in `timezone`). */
export interface TaskInput {
  title: string;
  type: TaskType;
  message?: string;
  prompt?: string;
  run_at?: string | null;
  timezone?: string;
  recurrence_type: RecurrenceType;
  recurrence_rule?: string | null;
  notification_channels?: string[];
  permission_mode?: PermissionMode;
  deliver_contact_id?: string | null;
  board_id?: string | null;
}
/** One run of a board's scheduled task (GET /scheduled-task-runs). */
export interface BoardTaskRun {
  id: string; task_id: string; scheduled_for: string; status: ExecutionStatus; result: string | null; error: string | null;
  title: string; type: TaskType; timezone: string; deliver_contact_id: string | null;
}

export interface SchedulerHealth {
  ok: boolean;
  scheduler: "ok" | "down";
  redis: string;
  postgres: "ok" | "down";
  worker: string;
  detail?: string;
}

export interface Notice {
  id: string;
  task_id: string | null;
  title: string;
  body: string;
  level: "info" | "warn" | "error";
  conversation_id: string | null;
  created_at: string;
}

export type ChatEvent =
  | { type: "run.start"; run_id: string; conversation: Conversation }
  | { type: "delta"; text: string }
  | { type: "status"; text: string }
  | ({ type: "tool.start" } & ToolEvent)
  | ({ type: "tool.end" } & ToolEvent)
  | { type: "confirm.request"; run_id: string; call_id: string; name: string; server: string; args: Record<string, unknown>; description: string }
  | { type: "done"; message: Message; stopped: boolean; conversation: Conversation }
  | { type: "error"; message: string };

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

/* ---------- Pakka bills (drafts the person confirms) ---------- */
export type DraftUser = { id: string; name: string; paid: number; owed: number };  // paise
export type ExpenseDraft = {
  id: string; kind: "bill" | "payment"; status: "draft" | "waiting" | "saving" | "saved" | "cancelled" | "superseded" | "expired" | "undone";
  description: string; cost: number; date: string; category: string; group: { id: string; name: string } | null;
  mode: "equal" | "exact" | "percent" | "shares" | "payment"; who: string; people: { id: string; name: string }[];
  users: DraftUser[]; notes: string; effect: string[]; after: string[]; result: string; expense_id: string | null;
  approval_id: string | null; contact_id: string | null; expires_at: number; saved_at: number | null; can_undo: boolean;
};
export type DraftEdits = { description?: string; date?: string; cost?: number; paid?: Record<string, number>; owed?: Record<string, number>; mode?: string };
export type PakkaBalances = {
  me: string; get_back: number; owe: number;
  friends: { id: string; name: string; net: number }[];
  groups: { id: string; name: string; type: string; simplified: boolean; members: { id: string; name: string; net: number }[];
    debts: { from: string; to: string; from_name: string; to_name: string; amount: number }[] }[];
};

/* ------------------------------------------------------------------ client boards and the team */
export type Slot = [number, number];  // minutes of the day
export interface TeamMember {
  contact_id: string; name: string; email: string; title: string; phone: string; mode: string; paused: boolean;
  job_hours: { days?: number[]; start?: string; end?: string }; checkin: boolean; reachable: boolean; boards: string[];
  role: string; switches: RoleRights; channels: string[];   // the workspace role, their own switches on top of it, where they reach Donna
}
/* Workspace roles (donna/roles.py): what each role may do is a table the super admin edits. */
export type RightValue = boolean | string | number;
export type RoleRights = Record<string, RightValue>;
export interface RightSpec { key: string; kind: "switch" | "choice" | "number"; group: string; label: string; help: string; values?: Record<string, string>; min?: number; max?: number }
export interface InviteLink { link: string; expires_at: number; bot: string }
export interface TeamDay extends TeamMember {
  day: string; answered: boolean; asked: boolean; slots: Slot[]; guess: Slot[]; raw: string; text: string;
  role_label: string; limit: number; used_today: number; invite_expires: number | null; can: string;
  web?: WebAccess;                    // their sign-in for the web app (the super admin's Team page)
  me?: boolean; shown?: boolean;      // a teammate's Team page: their own line, and whether their role shows this person's free time
}
export interface Attendee { contact_id: string; name: string; email: string; kind: "owner" | "team" | "client" }
export interface BoardMeeting {
  id: number; board_id: string | null; board_name: string; title: string; day: string; start: string; minutes: number; when: string;
  status: "suggested" | "booked" | "done" | "cancelled"; attendees: Attendee[]; meet_link: string; note: string; requested_by: string;
  rsvps: Record<string, { answer: "yes" | "late" | "no"; reason: string }>;
}
export interface BoardPerson {
  id: number; kind: "team" | "client"; contact_id: string | null; name: string; email: string; phone: string; role: string; role_label: string;
  title?: string; reachable?: boolean;
  invited_at?: number | null;   // when Donna told this team member about the board on WhatsApp
}
export interface BoardEntry { id: number; kind: "update" | "meeting" | "decision" | "stage" | "note"; text: string; author: string; source: string; at: number }
/** A task on a board. assignee: "" nobody, "owner" you, or a team member's contact id. due: YYYY-MM-DD or "". */
export interface BoardItem { id: number; text: string; done: number; created_at: number; assignee: string; assignee_name: string; due: string }
export interface BoardSuggestion { id?: number; text: string; reason: string; action: "meeting" | "item" | "note" }
export interface Board {
  id: string; name: string; tagline: string; template: string; stages: string[]; stage: string; stage_since: number | null;
  cover: string; icon: string; props: Record<string, string>; summary: string; archived: boolean; created_at: number; updated_at: number;
  about: string; offer: string; context: string;   // the client brief: who they are, what we offer them, context to remember
  ask_time: string; ask_by: string;                 // "HH:MM": Donna asks this board's team each evening when they are free ("" = off)
}
export interface BoardCard extends Board { my_role?: string; people: number; open_items: number; next_meeting: BoardMeeting | null; last_entry: { text: string; at: number } | null }
export interface BoardFull extends Board {
  people: BoardPerson[]; entries: BoardEntry[]; items: BoardItem[]; meetings: BoardMeeting[]; suggestions: BoardSuggestion[];
  hints: BoardSuggestion[]; team: TeamMember[]; roles: Record<string, string>; today: string;
  me?: BoardRights; my_role?: string;   // who is looking: the super admin, or a teammate with their role's rights on this board
}
export interface BoardsHome {
  boards: BoardCard[]; templates: Record<string, { label: string; stages: string[] }>; covers: string[]; roles: Record<string, string>;
  today: string; today_meetings: BoardMeeting[]; waiting: BoardMeeting[]; me?: { owner: boolean };
}
export interface TeamOverview {
  day: string; label: string; today: string; team: TeamDay[]; meetings: BoardMeeting[]; waiting: BoardMeeting[]; runs: Record<string, number>;
  window: Slot; candidates: { id: string; name: string }[];
  settings: Pick<Settings, "team_loop_enabled" | "team_checkin_time" | "team_nudge_time" | "team_plan_time" | "team_brief_time" | "team_days" | "team_reminder_minutes" | "board_ai_suggestions" | "board_admins_book">;
  messages: Record<string, { default: string; text: string }>;
  roles: { id: string; label: string; help: string }[]; rights: RightSpec[]; role_rights: Record<string, RoleRights>;
  role_defaults: Record<string, RoleRights>; super_only: string[];
  telegram: { connected: boolean; username: string; owner_linked: boolean }; workspace_name: string; agent_line: string;
  groups: TeamGroup[]; group_memory_days: number; board_options: { id: string; name: string }[];
  owner_name?: string;
  login?: { enabled: boolean; email: string };   // the web app's sign-in: on once the super admin has an account
  /** Set on a teammate's Team page (then most of the above is absent). `free`: whose free time their role shows. */
  me?: { contact_id: string; role: string; role_label: string; can: string; free: "off" | "boards" | "all"; limit: number; used_today: number };
}
/** A group chat Donna is in (donna/groups.py). board_id "" = a team group, not one client's. */
export interface TeamGroup {
  channel_id: string; chat_id: string; title: string; board_id: string; board_name: string; enabled: boolean;
  added_by_name: string; last_message_at: number | null;
}
export interface MeetingResult { ok: boolean; message: string; meeting: BoardMeeting | null }


/** Who is signed in. `rights` is a teammate's role (null for the super admin); `apps` are the dock's apps they get. */
export interface Me { id: string; name: string; email: string; is_owner: boolean; role: string; role_label: string; contact_id: string; rights: RoleRights | null; apps: string[] }
export interface AuthState { enabled: boolean; me: Me | null }
/** A teammate's sign-in for the web app, as their profile shows it. */
export interface WebAccess { email: string; active: boolean; last_login_at: number | null; link_expires: number | null }
export interface WebInvite { link: string; expires_at: number; email: string; web: WebAccess }
/** What whoever is signed in may do on one board (the super admin: `{owner: true}`, everything). */
export interface BoardRights {
  owner: boolean; contact_id?: string; role_label?: string; private?: boolean; all_tasks?: boolean;
  log?: boolean; task_done?: boolean; add_task?: boolean; schedule?: boolean; book?: boolean; add_member?: boolean; stage?: boolean;
  ask?: boolean; daily_ask?: boolean; availability?: boolean;
}
export const SIGNED_OUT = "donna:signed-out";

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, {
      method,
      headers: body instanceof FormData || body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body instanceof FormData ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Donna's server isn't running. Start it with scripts\\start.ps1.", 0);
  }
  if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event(SIGNED_OUT));   // the session ended: back to the sign-in page
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") detail = data.detail;
      else if (Array.isArray(data.detail)) detail = data.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch {
      /* keep the generic message */
    }
    throw new ApiError(detail, res.status);
  }
  const type = res.headers.get("content-type") || "";
  return (type.includes("application/json") ? res.json() : (res.text() as unknown)) as Promise<T>;
}

export const api = {
  /* signing in */
  authState: () => request<AuthState>("GET", "/auth/state"),
  login: (email: string, password: string) => request<AuthState>("POST", "/auth/login", { email, password }),
  setupLogin: (email: string, name: string, password: string) => request<AuthState>("POST", "/auth/setup", { email, name, password }),
  loginLink: (code: string) => request<{ name: string; email: string; new: boolean }>("GET", `/auth/link/${encodeURIComponent(code)}`),
  acceptLink: (code: string, password: string) => request<AuthState>("POST", "/auth/accept", { code, password }),
  logout: () => request<{ ok: boolean }>("POST", "/auth/logout"),
  changePassword: (current: string, next: string) => request<{ ok: boolean }>("POST", "/auth/password", { current, new: next }),
  webInvite: (contactId: string, email: string) => request<WebInvite>("POST", `/team/members/${contactId}/web-invite`, { email }),
  webRemove: (contactId: string) => request<{ ok: boolean }>("DELETE", `/team/members/${contactId}/web-access`),

  /* client boards and the team */
  boards: () => request<BoardsHome>("GET", "/boards"),
  board: (id: string) => request<BoardFull>("GET", `/boards/${id}`),
  createBoard: (body: { name: string; template: string; tagline?: string; cover?: string }) => request<Board>("POST", "/boards", body),
  updateBoard: (id: string, patch: Partial<Pick<Board, "name" | "tagline" | "summary" | "about" | "offer" | "context" | "stage" | "props" | "cover" | "icon" | "archived" | "ask_time">>) =>
    request<Board>("PATCH", `/boards/${id}`, patch),
  deleteBoard: (id: string) => request<{ ok: boolean }>("DELETE", `/boards/${id}`),
  boardImage: (id: string, slot: "cover" | "icon", file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<Board>("POST", `/boards/${id}/image/${slot}`, fd);
  },
  addBoardPerson: (id: string, body: { contact_id?: string; role?: string; name?: string; email?: string; phone?: string; invite?: boolean }) =>
    request<BoardPerson[]>("POST", `/boards/${id}/people`, body),
  inviteBoardPerson: (id: string, pid: number) => request<{ ok: boolean; message: string }>("POST", `/boards/${id}/people/${pid}/invite`),
  askBoard: (id: string) => request<{ day: string; asked: string[]; skipped: string[]; answered: string[] }>("POST", `/boards/${id}/ask`),
  updateBoardPerson: (id: string, pid: number, body: { role?: string; name?: string; email?: string; phone?: string }) =>
    request<BoardPerson[]>("PATCH", `/boards/${id}/people/${pid}`, body),
  removeBoardPerson: (id: string, pid: number) => request<BoardPerson[]>("DELETE", `/boards/${id}/people/${pid}`),
  addBoardEntry: (id: string, text: string, kind = "update") => request<BoardEntry>("POST", `/boards/${id}/entries`, { text, kind }),
  deleteBoardEntry: (id: string, eid: number) => request<{ ok: boolean }>("DELETE", `/boards/${id}/entries/${eid}`),
  addBoardItem: (id: string, text: string, assignee = "", due = "") => request<BoardItem>("POST", `/boards/${id}/items`, { text, assignee, due }),
  updateBoardItem: (id: string, iid: number, patch: Partial<Pick<BoardItem, "text" | "assignee" | "due">> & { done?: boolean }) =>
    request<BoardItem[]>("PATCH", `/boards/${id}/items/${iid}`, patch),
  setBoardItem: (id: string, iid: number, done: boolean) => request<BoardItem[]>("PATCH", `/boards/${id}/items/${iid}`, { done }),
  deleteBoardItem: (id: string, iid: number) => request<BoardItem[]>("DELETE", `/boards/${id}/items/${iid}`),
  refreshSuggestions: (id: string) => request<BoardSuggestion[]>("POST", `/boards/${id}/suggestions/refresh`),
  setSuggestion: (id: string, sid: number, status: "done" | "dismissed") => request<BoardSuggestion[]>("PATCH", `/boards/${id}/suggestions/${sid}`, { status }),
  createMeeting: (id: string, body: { title: string; day: string; start?: string; minutes: number; people?: number[]; with_client?: boolean; book?: boolean }) =>
    request<MeetingResult>("POST", `/boards/${id}/meetings`, body),
  bookMeeting: (mid: number, body: { day?: string; start?: string } = {}) => request<MeetingResult>("POST", `/meetings/${mid}/book`, body),
  placeMeeting: (mid: number) => request<BoardMeeting>("POST", `/meetings/${mid}/place`),
  cancelMeeting: (mid: number) => request<MeetingResult>("POST", `/meetings/${mid}/cancel`),
  meetings: (start: string, end: string, boardId = "") => request<BoardMeeting[]>("GET", `/meetings?start=${start}&end=${end}&board_id=${boardId}`),
  team: (day = "") => request<TeamOverview>("GET", `/team${day ? `?day=${day}` : ""}`),
  createMember: (body: { contact_id?: string; name?: string; phone?: string; email?: string; title?: string; job_hours?: TeamMember["job_hours"] | null; checkin?: boolean; role?: string }) =>
    request<TeamMember>("POST", "/team/members", body),
  updateMember: (cid: string, patch: { name?: string; email?: string; title?: string; job_hours?: TeamMember["job_hours"]; checkin?: boolean; role?: string; switches?: RoleRights }) =>
    request<TeamMember>("PATCH", `/team/members/${cid}`, patch),
  inviteMember: (cid: string) => request<InviteLink>("POST", `/team/members/${cid}/invite`),
  ownerLink: () => request<InviteLink>("POST", "/team/owner-link"),
  saveRoles: (roles: Record<string, RoleRights>) => request<{ role_rights: Record<string, RoleRights> }>("PUT", "/team/roles", { roles }),
  saveWorkspace: (name: string) => request<{ workspace_name: string; agent_line: string }>("PUT", "/team/workspace", { name }),
  updateGroup: (g: TeamGroup, patch: { board_id?: string; enabled?: boolean }) =>
    request<TeamGroup>("PATCH", `/team/groups/${g.channel_id}/${encodeURIComponent(g.chat_id)}`, patch),
  removeGroup: (g: TeamGroup) => request<{ ok: boolean }>("DELETE", `/team/groups/${g.channel_id}/${encodeURIComponent(g.chat_id)}`),
  saveGroupMemory: (days: number) => request<{ group_memory_days: number }>("PUT", "/team/group-memory", { days }),
  removeMember: (cid: string) => request<{ ok: boolean }>("DELETE", `/team/members/${cid}`),
  askTeam: (contactIds?: string[], day?: string) => request<{ day: string; asked: string[]; skipped: string[] }>("POST", "/team/checkin", { contact_ids: contactIds, day }),
  planTeam: (day?: string) => request<{ day: string; meetings: BoardMeeting[] }>("POST", "/team/plan", { day }),
  setMemberAvailability: (contact_id: string, day: string, text: string) => request<unknown>("POST", "/team/availability", { contact_id, day, text }),
  saveTeamMessages: (messages: Record<string, string>) => request<{ ok: boolean }>("PUT", "/team/messages", { messages }),
  expenseDraft: (id: string) => request<ExpenseDraft>("GET", `/expense-drafts/${id}`),
  saveDraft: (id: string, edits?: DraftEdits) => request<ExpenseDraft>("POST", `/expense-drafts/${id}/save`, { edits: edits ?? null }),
  cancelDraft: (id: string) => request<ExpenseDraft>("POST", `/expense-drafts/${id}/cancel`),
  undoDraft: (id: string) => request<ExpenseDraft>("POST", `/expense-drafts/${id}/undo`),
  pakkaBalances: () => request<PakkaBalances>("GET", "/pakka/balances"),
  pakkaPeople: () => request<{ connected: boolean; people: PakkaPerson[] }>("GET", "/pakka/people"),
  health: () => request<Health>("GET", "/health"),
  conversations: (q = "") => request<Conversation[]>("GET", `/conversations${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  createConversation: () => request<Conversation>("POST", "/conversations"),
  updateConversation: (id: string, patch: { title?: string; pinned?: boolean }) =>
    request<Conversation>("PATCH", `/conversations/${id}`, patch),
  deleteConversation: (id: string) => request("DELETE", `/conversations/${id}`),
  messages: (id: string) => request<Message[]>("GET", `/conversations/${id}/messages`),
  confirm: (runId: string, callId: string, approved: boolean) =>
    request("POST", `/runs/${runId}/confirm`, { call_id: callId, approved }),
  cancel: (runId: string) => request("POST", `/runs/${runId}/cancel`),

  connections: () => request<Connection[]>("GET", "/connections"),
  patchConnection: (id: string, patch: { enabled?: boolean; disabled_tools?: string[] }) =>
    request("PATCH", `/connections/${id}`, patch),
  uploadGoogleCredentials: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<{ ok: boolean; project_id: string; filename: string }>("POST", "/connections/google/credentials", fd);
  },
  authorizeGoogle: () => request<{ ok: boolean; email: string }>("POST", "/connections/google/authorize"),
  // Donna on a server: sign in from this browser in two steps (open Google's link, paste the address it lands on)
  googleSignInStart: () => request<{ ok: boolean; url: string; lands_on: string }>("POST", "/connections/google/authorize/start"),
  googleSignInFinish: (pasted: string) => request<{ ok: boolean; email: string }>("POST", "/connections/google/authorize/finish", { pasted }),
  testGoogle: () => request<{ events: string[]; emails: string[] }>("POST", "/connections/google/test"),
  disconnectGoogle: (forgetClient = false) => request("DELETE", `/connections/google?forget_client=${forgetClient}`),
  connectNotion: (token: string) => request<{ ok: boolean; pages: string[] }>("POST", "/connections/notion", { token }),
  disconnectNotion: () => request("DELETE", "/connections/notion"),
  connectImages: (account_id: string, token: string) =>
    request<{ ok: boolean; image: string; model: string; seconds: number }>("POST", "/connections/images", { account_id, token }),
  disconnectImages: () => request("DELETE", "/connections/images"),
  imageModels: () => request<{ current: string; models: ImageModel[] }>("GET", "/images/models"),
  connectJira: (site: string, email: string, token: string) =>
    request<{ ok: boolean; site: string; name: string; projects: JiraProject[] }>("POST", "/connections/jira", { site, email, token }),
  disconnectJira: () => request("DELETE", "/connections/jira"),
  connectPakka: (url: string, key: string) => request<{ ok: boolean; url: string; name: string }>("POST", "/connections/pakka", { url, key }),
  disconnectPakka: () => request("DELETE", "/connections/pakka"),
  jiraProjects: () => request<{ projects: JiraProject[]; shared: string[] }>("GET", "/jira/projects"),
  testServer: (cfg: ServerConfig) => request<{ ok: boolean; tools: ToolInfo[] }>("POST", "/mcp-servers/test", cfg),
  addServer: (cfg: ServerConfig) => request<{ id: string; state: string; error: string }>("POST", "/mcp-servers", cfg),
  removeServer: (id: string) => request("DELETE", `/mcp-servers/${id}`),
  restartServer: (id: string) => request<{ state: string; error: string; tools: number }>("POST", `/mcp-servers/${id}/restart`),

  settings: () => request<Settings>("GET", "/settings"),
  saveSettings: (patch: Partial<Settings>) => request<Settings>("PUT", "/settings", patch),
  saveGroqKey: (key?: string) => request<{ ok: boolean; models: string[]; hint: string }>("PUT", "/settings/groq-key", { key }),
  wipe: () => request<{ ok: boolean; deleted: number }>("POST", "/wipe"),
  openDataFolder: () => request("POST", "/open-data-folder"),

  schedulerHealth: () => request<SchedulerHealth>("GET", "/scheduler/health"),
  tasks: (boardId = "") => request<ScheduledTask[]>("GET", `/scheduled-tasks${boardId ? `?board_id=${boardId}` : ""}`),
  boardTaskRuns: (boardId: string) => request<BoardTaskRun[]>("GET", `/scheduled-task-runs?board_id=${boardId}`),
  task: (id: string) => request<ScheduledTask>("GET", `/scheduled-tasks/${id}`),
  createTask: (t: TaskInput) => request<ScheduledTask>("POST", "/scheduled-tasks", t),
  updateTask: (id: string, patch: Partial<TaskInput>) => request<ScheduledTask>("PATCH", `/scheduled-tasks/${id}`, patch),
  deleteTask: (id: string) => request("DELETE", `/scheduled-tasks/${id}`),
  previewTask: (t: Pick<TaskInput, "run_at" | "timezone" | "recurrence_type" | "recurrence_rule">) =>
    request<{ runs: string[] }>("POST", "/scheduled-tasks/preview", t),
  taskAction: (id: string, action: "cancel" | "pause" | "resume" | "run") =>
    request<ScheduledTask>("POST", `/scheduled-tasks/${id}/${action}`),
  snoozeTask: (id: string, minutes: number) => request<ScheduledTask>("POST", `/scheduled-tasks/${id}/snooze`, { minutes }),
  notifications: () => request<Notice[]>("GET", "/notifications"),
  markNotificationsRead: (ids: string[]) => request("POST", "/notifications/read", { ids }),

  channels: () => request<Channel[]>("GET", "/channels"),
  channelStatus: (id: string) => request<Channel>("GET", `/channels/${id}/status`),
  connectChannel: (type: string) => request<Channel>("POST", `/channels/${type}/connect`),
  disconnectChannel: (id: string) => request<Channel>("POST", `/channels/${id}/disconnect`),
  forgetChannel: (id: string) => request<Channel>("DELETE", `/channels/${id}`),
  pauseChannel: (id: string, paused: boolean) => request<Channel>("POST", `/channels/${id}/${paused ? "pause" : "resume"}`),
  channelQr: (id: string) => request<{ status: string; qr?: string }>("GET", `/channels/${id}/qr`),
  whatsappSetup: () => request<GatewaySetup>("POST", "/channels/whatsapp/setup"),
  whatsappSetupState: () => request<GatewaySetup>("GET", "/channels/whatsapp/setup"),
  telegramToken: (token: string) => request<Channel>("PUT", "/channels/telegram/token", { token }),

  capabilities: () => request<Capability[]>("GET", "/capabilities"),
  contacts: (q = "", discovered?: boolean) => request<Contact[]>("GET", `/contacts?q=${encodeURIComponent(q)}${discovered === undefined ? "" : `&discovered=${discovered}`}`),
  contact: (id: string) => request<Contact>("GET", `/contacts/${id}`),
  createContact: (c: Partial<Contact> & { display_name: string; channel_id?: string; address?: string; is_owner?: boolean }) =>
    request<Contact>("POST", "/contacts", c),
  updateContact: (id: string, patch: Partial<Contact>) => request<Contact>("PATCH", `/contacts/${id}`, patch),
  deleteContact: (id: string) => request("DELETE", `/contacts/${id}`),
  makeOwner: (id: string) => request<Contact>("POST", `/contacts/${id}/owner`),
  setPolicy: (id: string, channel_id: string, capabilities: Record<string, CapLevel>) =>
    request<Record<string, Record<string, CapLevel>>>("PUT", `/contacts/${id}/policies`, { channel_id, capabilities }),
  clearPolicy: (id: string, channel_id: string) => request("DELETE", `/contacts/${id}/policies/${channel_id}`),
  addIdentity: (id: string, channel_id: string, address: string) => request<Contact>("POST", `/contacts/${id}/identities`, { channel_id, address }),
  removeIdentity: (id: string, identityId: string) => request<Contact>("DELETE", `/contacts/${id}/identities/${identityId}`),
  contactMemories: (id: string) => request<Memory[]>("GET", `/contacts/${id}/memories`),
  addContactMemory: (id: string, content: string) => request<Memory>("POST", `/contacts/${id}/memories`, { content }),
  deleteContactMemory: (id: string, mid: string) => request("DELETE", `/contacts/${id}/memories/${mid}`),

  inbox: (f: { channel_id?: string; contact_id?: string; status?: string; q?: string } = {}) =>
    request<InboxConversation[]>("GET", `/inbox?${new URLSearchParams(Object.entries(f).filter(([, v]) => v) as [string, string][])}`),
  inboxCounts: () => request<InboxCounts>("GET", "/inbox/counts"),
  inboxMessages: (id: string) => request<ChannelMessage[]>("GET", `/inbox/${id}/messages`),
  inboxSend: (id: string, text: string) => request("POST", `/inbox/${id}/send`, { text }),
  inboxArchive: (id: string, archived: boolean) => request<InboxConversation>("POST", `/inbox/${id}/archive`, { archived }),
  inboxSummarize: (id: string) => request<{ summary: string }>("POST", `/inbox/${id}/summarize`),
  inboxDelete: (id: string) => request("DELETE", `/inbox/${id}`),
  retryEvent: (eventId: string) => request("POST", `/inbox/events/${eventId}/retry`),

  requestTypes: () => request<{ types: Record<string, string>; statuses: RequestStatus[] }>("GET", "/requests/types"),
  requests: (f: { contact_id?: string; channel_id?: string; type?: string; status?: string } = {}) =>
    request<ContactRequest[]>("GET", `/requests?${new URLSearchParams(Object.entries(f).filter(([, v]) => v) as [string, string][])}`),
  updateRequest: (id: number, patch: { status?: RequestStatus; outcome?: string; notify_contact?: boolean;
    book?: { start: string; end: string; title?: string; add_meet?: boolean } }) =>
    request<ContactRequest>("PATCH", `/requests/${id}`, patch),
  requestClash: (id: number) => request<Clash>("GET", `/requests/${id}/clash`),

  availability: () => request<Availability>("GET", "/availability"),
  setAvailability: (mode: StatusMode, detail = "", until: number | null = null) =>
    request<Availability>("PUT", "/availability", { mode, detail, until }),

  approvals: (status?: string) => request<Approval[]>("GET", `/approvals${status ? `?status=${status}` : ""}`),
  approve: (id: string, text?: string) => request<Approval>("POST", `/approvals/${id}/approve`, { text }),
  reject: (id: string) => request<Approval>("POST", `/approvals/${id}/reject`),

  memories: () => request<Memory[]>("GET", "/memories"),
  addMemory: (content: string) => request<Memory>("POST", "/memories", { content }),
  deleteMemory: (id: string) => request("DELETE", `/memories/${id}`),
  audit: (outcome?: string) => request<AuditRecord[]>("GET", `/audit${outcome ? `?outcome=${outcome}` : ""}`),
};

export interface ServerConfig {
  name: string;
  transport: "stdio" | "http";
  command: string;
  args: string;
  url: string;
  env: Record<string, string>;
  disabled_tools?: string[];
}

/** POST a chat message and feed each SSE event to `onEvent` until the stream ends. */
export async function streamChat(
  conversationId: string,
  text: string,
  connections: string[],
  onEvent: (ev: ChatEvent) => void,
  mode?: PermissionMode,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`/api/v1/conversations/${conversationId}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, connections, mode }),
    });
  } catch {
    throw new ApiError("Donna's server isn't running. Start it with scripts\\start.ps1.", 0);
  }
  if (!res.ok || !res.body) {
    let detail = `Request failed (${res.status})`;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* keep the generic message */
    }
    throw new ApiError(detail, res.status);
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let cut: number;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      const data = block
        .split("\n")
        .filter((l) => l.startsWith("data: "))
        .map((l) => l.slice(6))
        .join("\n");
      if (data) onEvent(JSON.parse(data) as ChatEvent);
    }
  }
}
