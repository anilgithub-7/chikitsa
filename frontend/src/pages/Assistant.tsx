import { useEffect, useRef, useState } from "react";
import { api, ApiError, type AgentReply, type ToolCall, type ToolList } from "../lib/api";
import { duration } from "../lib/format";
import { Page } from "../components/Page";
import { IconSend, IconShield } from "../components/icons";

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

const OPENERS = [
  "What appointments do I have coming up?",
  "What medicine am I taking and what is it for?",
  "Find me a cardiologist in Kathmandu",
  "What does the record say about type 2 diabetes?",
];

export default function Assistant() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [tools, setTools] = useState<ToolList | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.get<ToolList>("/api/agent/tools/").then(setTools).catch(() => undefined);
  }, []);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [turns, busy]);

  async function ask(question: string) {
    const trimmed = question.trim();
    if (!trimmed || busy) return;
    setDraft("");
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

  return (
    <Page title="Assistant" note={tools ? tools.scope : undefined}>
      <div className="assistant">
        <section className="thread">
          <div className="thread-scroll" ref={scrollRef}>
            {turns.length === 0 && (
              <div style={{ margin: "auto 0", padding: "8px 2px" }}>
                <h2 style={{ marginBottom: 6 }}>Ask about your records</h2>
                <p style={{ color: "var(--ink-faint)", fontSize: 13, maxWidth: "58ch" }}>
                  Answers come from the clinic database through the tools listed
                  on the right. Nothing is answered from memory, and each reply
                  shows which lookups produced it.
                </p>
                <div className="suggestions">
                  {OPENERS.map((o) => (
                    <button key={o} className="suggestion" onClick={() => void ask(o)}>{o}</button>
                  ))}
                </div>
              </div>
            )}

            {turns.map((turn, i) => (
              <article key={i} className={`turn ${turn.role === "agent" ? "turn-agent" : ""}`}>
                <div className="turn-mark">{turn.role === "agent" ? "च" : "You"}</div>
                <div className="turn-body">
                  <div className={`turn-text ${turn.refused ? "is-refused" : ""}`}>{turn.text}</div>
                  {turn.role === "agent" && <TurnMeta turn={turn} />}
                </div>
              </article>
            ))}

            {busy && (
              <article className="turn turn-agent">
                <div className="turn-mark">च</div>
                <div className="turn-body">
                  <span className="dot-typing"><i /><i /><i /></span>
                  <div className="turn-meta">
                    checking the question, then reading the records
                  </div>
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
              Enter to send, Shift+Enter for a new line. Replies take a few seconds --
              two safety passes and a lookup run for every question.
            </div>
          </div>
        </section>

        <aside className="aside">
          <div className="panel">
            <div className="panel-head">
              <IconShield />
              <h2>What it can reach</h2>
            </div>
            <div className="panel-body">
              <p style={{ fontSize: 12.5, color: "var(--ink-faint)", margin: 0 }}>
                {tools
                  ? `${tools.tools.length} of ${tools.tools_total} tools, for your role. Every one is scoped to your own rows before it runs.`
                  : "Loading..."}
              </p>
            </div>
          </div>

          {tools && (
            <div className="panel">
              <div className="panel-head"><h2>Tools</h2></div>
              <div className="panel-body">
                {tools.tools.map((t) => (
                  <div key={t.name} className="tool-line">
                    <div style={{ minWidth: 0 }}>
                      <div className="tool-name">
                        {t.name}
                        {t.writes && <span className="tag" style={{ marginLeft: 6 }}>writes</span>}
                      </div>
                      <div className="tool-desc">{t.description}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </aside>
      </div>
    </Page>
  );
}

function TurnMeta({ turn }: { turn: Turn }) {
  const calls = turn.toolCalls ?? [];
  return (
    <>
      {turn.suppressed && (
        <div className="notice notice-warn" style={{ marginTop: 9, marginBottom: 0 }}>
          The draft answer named someone the records never returned, so it was
          withheld. That is a guard against a real value being relabelled with
          the wrong person's name.
        </div>
      )}
      <div className="turn-meta">
        {turn.ms !== undefined && <span>{duration(turn.ms)}</span>}
        {turn.rounds ? <span>· {turn.rounds} round{turn.rounds > 1 ? "s" : ""}</span> : null}
        {calls.map((c, i) => (
          <span key={i} className={`chip ${c.ok ? "" : "chip-stop"}`} title={c.error ?? ""}>
            {c.name}{c.ok ? "" : " ✕"}
          </span>
        ))}
        {turn.category && <span className="chip chip-stop">{turn.category}</span>}
      </div>
    </>
  );
}
