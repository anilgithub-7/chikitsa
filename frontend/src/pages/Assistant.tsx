import { useCallback, useEffect, useRef, useState } from "react";
import {
  api, ApiError, type AgentReply, type ConfirmReply, type Conversation,
  type ConversationDetail, type Paged, type PendingAction, type ToolCall,
  type ToolList,
} from "../lib/api";
import { duration, relative } from "../lib/format";
import { ConfirmDialog, Notice, Page, Pill } from "../components/ui";
import { Thinking, useToast } from "../components/feedback";
import { useAuth } from "../lib/auth";
import { friendlyScope, groupCapabilities } from "../lib/capabilities";
import {
  IconHistory, IconPlus, IconSend, IconShield, IconTrash,
} from "../components/icons";

interface Turn {
  role: "user" | "agent";
  text: string;
  refused?: boolean;
  category?: string;
  suppressed?: boolean;
  toolCalls?: ToolCall[];
  ms?: number;
  rounds?: number;
}

const OPENERS_BY_ROLE: Record<string, string[]> = {
  patient: [
    "What appointments do I have coming up?",
    "What medicine am I taking and what is it for?",
    "Find me a cardiologist in Kathmandu",
    "What does the record say about type 2 diabetes?",
  ],
  doctor: [
    "Who is in my queue today?",
    "Give me a summary for my next patient",
    "Record a diagnosis of asthma for appointment 4",
    "What is paracetamol usually prescribed for?",
  ],
  admin: [
    "How many appointments are scheduled?",
    "What does the record say about hypertension?",
  ],
};

export default function Assistant() {
  const { user } = useAuth();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [tools, setTools] = useState<ToolList | null>(null);
  // Remembered, because whoever wants the registry view wants it every time.
  const [raw, setRaw] = useState(
    () => localStorage.getItem("chikitsa.tools.raw") === "1",
  );
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [confirming, setConfirming] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const toast = useToast();

  const openers = OPENERS_BY_ROLE[user?.role ?? "patient"] ?? OPENERS_BY_ROLE.patient;

  const loadConversations = useCallback(() => {
    api.get<Paged<Conversation>>("/api/conversations/")
      .then((p) => setConversations(p.results))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    api.get<ToolList>("/api/agent/tools/").then(setTools).catch(() => undefined);
    loadConversations();
  }, [loadConversations]);

  useEffect(() => {
    scrollRef.current?.scrollTo({
      top: scrollRef.current.scrollHeight, behavior: "smooth",
    });
  }, [turns, busy]);

  /** Resume a stored conversation. The backend has exposed these all along
   *  and the interface never called them, so chat history was lost on every
   *  reload. */
  async function resume(id: number) {
    try {
      const detail = await api.get<ConversationDetail>(`/api/conversations/${id}/`);
      setConversationId(detail.id);
      setPending(null);
      setTurns(detail.messages
        .filter((m) => m.role === "user" || m.role === "assistant")
        .map((m) => ({
          role: m.role === "user" ? "user" : "agent",
          text: m.content,
          refused: m.refused,
          category: m.category,
          suppressed: m.grounding_suppressed,
          toolCalls: m.tool_calls,
          ms: m.latency_ms,
        })));
    } catch {
      /* a conversation that will not load is not worth an error banner */
    }
  }

  async function discard(id: number) {
    try {
      await api.del(`/api/conversations/${id}/`);
      if (conversationId === id) { setConversationId(null); setTurns([]); }
      loadConversations();
    } catch { /* ignore */ }
  }

  function startNew() {
    setConversationId(null);
    setTurns([]);
    setPending(null);
  }

  async function ask(question: string) {
    const trimmed = question.trim();
    if (!trimmed || busy) return;
    setDraft("");
    setPending(null);
    setTurns((t) => [...t, { role: "user", text: trimmed }]);
    setBusy(true);
    try {
      const reply = await api.post<AgentReply>("/api/agent/ask/", {
        question: trimmed,
        conversation_id: conversationId,
      });
      setConversationId(reply.conversation_id);
      setTurns((t) => [...t, {
        role: "agent",
        text: reply.answer,
        refused: reply.refused,
        category: reply.category,
        suppressed: reply.grounding_suppressed,
        toolCalls: reply.tool_calls,
        ms: reply.ms,
        rounds: reply.rounds,
      }]);
      if (reply.pending_action) {
        setPending(reply.pending_action);
        toast.info("A change needs your approval", reply.pending_action.summary);
      }
      loadConversations();
    } catch (err) {
      setTurns((t) => [...t, {
        role: "agent",
        text: err instanceof ApiError ? err.message : "Something went wrong.",
        refused: true,
      }]);
    } finally {
      setBusy(false);
    }
  }

  /** Redeem the signed token. The write happens here and nowhere else —
   *  the model proposed it and never performed it. */
  async function confirm() {
    if (!pending) return;
    setConfirming(true);
    try {
      const done = await api.post<ConfirmReply>("/api/agent/confirm/", {
        token: pending.token,
        conversation_id: conversationId,
      });
      setTurns((t) => [...t, {
        role: "agent", text: done.answer, refused: !done.ok,
      }]);
      setPending(null);
      if (done.ok) toast.ok("Done", done.answer);
      else toast.danger("Refused", done.answer);
    } catch (e) {
      setTurns((t) => [...t, {
        role: "agent",
        text: e instanceof ApiError ? e.message : "That confirmation was refused.",
        refused: true,
      }]);
      setPending(null);
    } finally {
      setConfirming(false);
    }
  }

  return (
    <Page
      title="Assistant"
      note={friendlyScope(user?.role)}
      actions={
        <button className="btn" onClick={startNew} disabled={turns.length === 0}>
          <IconPlus />New
        </button>
      }
    >
      <div className="assistant">
        <section className="thread">
          <div className="thread-scroll" ref={scrollRef}>
            {turns.length === 0 && (
              <div style={{ margin: "auto 0", padding: "8px 2px" }}>
                <h2 style={{ marginBottom: 6 }}>
                  {user?.role === "doctor" ? "Ask about your clinic" : "Ask about your records"}
                </h2>
                <p className="muted" style={{ fontSize: 13, maxWidth: "58ch" }}>
                  Answers come from the clinic database through the tools listed
                  on the right. Nothing is answered from memory, and each reply
                  shows which lookups produced it.
                </p>
                <div className="suggestions">
                  {openers.map((o) => (
                    <button key={o} className="suggestion" onClick={() => void ask(o)}>
                      {o}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {turns.map((turn, i) => (
              <article key={i} className={`turn ${turn.role === "agent" ? "turn-agent" : ""}`}>
                <div className="turn-mark">{turn.role === "agent" ? "च" : "You"}</div>
                <div className="turn-body">
                  <div className={`turn-text ${turn.refused ? "is-refused" : ""}`}>
                    {turn.text}
                  </div>
                  {turn.role === "agent" && <TurnMeta turn={turn} />}
                </div>
              </article>
            ))}

            {busy && (
              <article className="turn turn-agent">
                <div className="turn-mark">च</div>
                <div className="turn-body">
                  <Thinking />
                </div>
              </article>
            )}
          </div>

          <div className="composer">
            <div className="composer-row">
              <textarea
                value={draft}
                placeholder="Ask about an appointment, a prescription, a diagnosis, or a doctor..."
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void ask(draft);
                  }
                }}
                rows={1}
              />
              <button className="btn btn-primary" disabled={busy || !draft.trim()}
                      onClick={() => void ask(draft)}>
                <IconSend />Ask
              </button>
            </div>
            <div className="composer-hint">
              Enter to send, Shift+Enter for a new line. Replies take a few
              seconds — two safety passes and a lookup run for every question.
            </div>
          </div>
        </section>

        <aside className="aside">
          <div className="panel panel-accent">
            <div className="panel-head">
              <IconShield />
              <h2>What it can reach</h2>
            </div>
            <div className="panel-body">
              <p className="small muted" style={{ margin: 0 }}>
                {tools
                  ? `Every answer comes from the clinic's own records, looked up at the moment you ask, and narrowed to what you are allowed to see before the lookup runs.`
                  : "Loading..."}
              </p>
            </div>
          </div>

          {conversations.length > 0 && (
            <div className="panel">
              <div className="panel-head">
                <IconHistory />
                <h2>History</h2>
              </div>
              <div className="panel-body" style={{ padding: 8 }}>
                {conversations.slice(0, 8).map((c) => (
                  <div key={c.id} className="row" style={{ gap: 2 }}>
                    <button
                      className="convo-line"
                      aria-current={conversationId === c.id}
                      onClick={() => void resume(c.id)}
                    >
                      <span className="convo-title">{c.title || "Untitled"}</span>
                      <span className="convo-when">{relative(c.updated_at)}</span>
                    </button>
                    <button
                      className="btn btn-quiet btn-sm"
                      aria-label={`Delete ${c.title || "conversation"}`}
                      onClick={() => void discard(c.id)}
                    >
                      <IconTrash />
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {tools && (
            <div className="panel">
              <div className="panel-head">
                <h2>{raw ? "Tools" : "What I can do for you"}</h2>
                <button
                  className="btn btn-quiet btn-sm"
                  aria-pressed={raw}
                  onClick={() => setRaw((v) => {
                    localStorage.setItem("chikitsa.tools.raw", v ? "0" : "1");
                    return !v;
                  })}
                  title={raw
                    ? "Show these as things you can ask for"
                    : "Show the real tool names and which ones write"}
                >
                  {raw ? "Plain view" : "Technical"}
                </button>
              </div>

              {raw ? (
                <div className="panel-body">
                  <p className="small muted" style={{ margin: "0 0 8px" }}>
                    {tools.tools.length} of {tools.tools_total} registered tools are
                    exposed to role <code>{tools.role}</code>. The list comes from the
                    backend registry, so it cannot drift from what the agent can call.
                  </p>
                  {tools.tools.map((t) => (
                    <div key={t.name} className="tool-line">
                      <div style={{ minWidth: 0 }}>
                        <div className="tool-name">
                          {t.name}
                          {t.writes && <Pill tone="warn">writes</Pill>}
                        </div>
                        <div className="tool-desc">{t.description}</div>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="panel-body cap-scroll">
                  {groupCapabilities(tools.tools, tools.role).map((g) => (
                    <div key={g.id} className="cap-group">
                      <h3 className="cap-title">{g.title}</h3>
                      {g.note && <p className="cap-note">{g.note}</p>}
                      {g.items.map(({ tool, copy }) => (
                        <div key={tool.name} className="cap">
                          <div className="cap-label">
                            {copy.label}
                            {tool.writes && <Pill tone="accent">asks you first</Pill>}
                          </div>
                          {copy.say && (
                            <button
                              className="cap-say"
                              onClick={() => void ask(copy.say)}
                              disabled={busy}
                              title="Ask this"
                            >
                              &ldquo;{copy.say}&rdquo;
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </aside>
      </div>

      {pending && (
        <ConfirmDialog
          tone="warn"
          title="Confirm this change"
          confirmLabel="Yes, do it"
          busy={confirming}
          onCancel={() => setPending(null)}
          onConfirm={() => void confirm()}
          body={
            <>
              <p style={{ fontSize: 15, fontWeight: 540 }}>{pending.summary}</p>
              <Notice tone="info">
                The assistant has <strong>not</strong> made this change. It
                proposed it, and the proposal is a signed token that expires in
                five minutes. Nothing is written until you agree here.
              </Notice>
              <div className="row row-wrap" style={{ gap: 6 }}>
                <Pill mono>{pending.tool}</Pill>
                {Object.entries(pending.arguments).map(([k, v]) => (
                  <Pill key={k} mono>{k}={String(v)}</Pill>
                ))}
              </div>
            </>
          }
        />
      )}
    </Page>
  );
}

function TurnMeta({ turn }: { turn: Turn }) {
  const calls = turn.toolCalls ?? [];
  return (
    <>
      {turn.suppressed && (
        <div className="notice notice-warn" style={{ marginTop: 9, marginBottom: 0 }}>
          <div>
            The draft answer named someone the records never returned, so it was
            withheld. That is a guard against a real value being relabelled with
            the wrong person's name.
          </div>
        </div>
      )}
      <div className="turn-meta">
        {turn.ms !== undefined && turn.ms > 0 && <span>{duration(turn.ms)}</span>}
        {turn.rounds ? <span>· {turn.rounds} round{turn.rounds > 1 ? "s" : ""}</span> : null}
        {calls.map((c, i) => (
          <span key={i} className={`chip ${c.ok ? "chip-ok" : "chip-stop"}`} title={c.error ?? ""}>
            {c.name}{c.ok ? "" : " ✕"}
          </span>
        ))}
        {turn.category && <span className="chip chip-stop">{turn.category}</span>}
      </div>
    </>
  );
}
