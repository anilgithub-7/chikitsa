/**
 * Feedback primitives: toasts, animated figures, a stepper, and the agent's
 * thinking indicator.
 *
 * All of it is informational. A number counts up so you can see it is a live
 * reading; the agent names its stages because a bare spinner for seventy
 * seconds reads as a hang. Nothing here is required for the app to work, and
 * `prefers-reduced-motion` disables the animation wholesale in CSS.
 */
import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef,
  useState, type ReactNode,
} from "react";
import { IconAlert, IconCheck, IconInfo } from "./icons";

/* --- toasts --------------------------------------------------------------- */

type Tone = "ok" | "danger" | "info";

interface Toast {
  id: number;
  tone: Tone;
  title: string;
  text?: string;
  leaving?: boolean;
}

interface ToastApi {
  ok: (title: string, text?: string) => void;
  danger: (title: string, text?: string) => void;
  info: (title: string, text?: string) => void;
}

const ToastContext = createContext<ToastApi | null>(null);

const ICON: Record<Tone, ReactNode> = {
  ok: <IconCheck />,
  danger: <IconAlert />,
  info: <IconInfo />,
};

const LIFETIME_MS = 4200;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(1);
  // Timers are tracked so unmounting mid-flight does not leave a setTimeout
  // holding a reference to a dead setState.
  const timers = useRef<number[]>([]);

  useEffect(() => () => { timers.current.forEach(clearTimeout); }, []);

  const push = useCallback((tone: Tone, title: string, text?: string) => {
    const id = next.current++;
    setToasts((t) => [...t, { id, tone, title, text }]);
    timers.current.push(window.setTimeout(() => {
      setToasts((t) => t.map((x) => (x.id === id ? { ...x, leaving: true } : x)));
      timers.current.push(window.setTimeout(
        () => setToasts((t) => t.filter((x) => x.id !== id)), 200,
      ));
    }, LIFETIME_MS));
  }, []);

  const api = useMemo<ToastApi>(() => ({
    ok: (title, text) => push("ok", title, text),
    danger: (title, text) => push("danger", title, text),
    info: (title, text) => push("info", title, text),
  }), [push]);

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="toast-rail" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast toast-${t.tone}${t.leaving ? " is-leaving" : ""}`}>
            {ICON[t.tone]}
            <div className="toast-body">
              <div className="toast-title">{t.title}</div>
              {t.text && <div className="toast-text">{t.text}</div>}
            </div>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

/**
 * Toasts are optional: a component outside the provider gets a no-op rather
 * than a crash, so a page can be rendered in isolation in a test.
 */
export function useToast(): ToastApi {
  const value = useContext(ToastContext);
  return value ?? { ok: () => {}, danger: () => {}, info: () => {} };
}

/* --- animated figure ------------------------------------------------------ */

/**
 * Count from 0 to `value` once, on mount and whenever the value changes.
 *
 * `requestAnimationFrame` rather than an interval, so it runs at the display's
 * rate and stops when the tab is hidden. Non-numeric values (the "--" a
 * loading stat shows) pass straight through.
 */
export function Figure({ value, duration = 620 }: { value: number | string; duration?: number }) {
  const [shown, setShown] = useState(typeof value === "number" ? 0 : value);
  const frame = useRef(0);

  useEffect(() => {
    if (typeof value !== "number") { setShown(value); return; }
    if (value === 0) { setShown(0); return; }

    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced) { setShown(value); return; }

    const started = performance.now();
    const tick = (now: number) => {
      const t = Math.min((now - started) / duration, 1);
      // ease-out cubic: fast first, settling at the end
      setShown(Math.round(value * (1 - Math.pow(1 - t, 3))));
      if (t < 1) frame.current = requestAnimationFrame(tick);
    };
    frame.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame.current);
  }, [value, duration]);

  return <span className="tick">{shown}</span>;
}

/* --- stepper -------------------------------------------------------------- */

export function Stepper({ steps, current }: { steps: string[]; current: number }) {
  return (
    <div className="stepper">
      {steps.map((label, i) => (
        <div key={label} style={{ display: "contents" }}>
          <div className={`step${i === current ? " is-active" : i < current ? " is-done" : ""}`}>
            <div className="step-dot">{i < current ? <IconCheck /> : i + 1}</div>
            <div className="step-label">{label}</div>
          </div>
          {i < steps.length - 1 && (
            <div className={`step-bar${i < current ? " is-filled" : ""}`} />
          )}
        </div>
      ))}
    </div>
  );
}

/* --- thinking ------------------------------------------------------------- */

const STAGES = [
  "Checking the question",
  "Reading the records",
  "Drafting an answer",
  "Checking the answer",
];

/**
 * Walks the named stages on a timer.
 *
 * Be clear about what this is: the backend does not stream progress, so these
 * are *expected* stages on a plausible schedule, not observed ones. They are
 * honest about the order the harness actually works in — guardrail, tools,
 * generation, output guardrail — and dishonest about the timing. Real
 * per-stage events arrive when the SSE endpoint does.
 */
export function Thinking() {
  const [stage, setStage] = useState(0);

  useEffect(() => {
    const id = window.setInterval(
      () => setStage((s) => Math.min(s + 1, STAGES.length - 1)),
      9000,
    );
    return () => clearInterval(id);
  }, []);

  return (
    <div className="thinking">
      <div className="progress-hair"><i /></div>
      {STAGES.map((label, i) => (
        <div
          key={label}
          className={`thinking-stage${i === stage ? " is-now" : i < stage ? " is-past" : ""}`}
        >
          <span className="dot" />
          {label}
        </div>
      ))}
    </div>
  );
}
