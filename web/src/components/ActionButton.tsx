/** The one button for actions that do something (bit83).
 *
 * Raw async click handlers are banned by ratchet
 * because each one re-decides pending, double-clicks and errors —
 * and some decide wrong (a second click sends twice, a failure
 * vanishes, a spinner never ends). ActionButton decides once:
 *
 * - pending: disabled, aria-busy, pending words with a spinner;
 * - double-click guard: a synchronous ref, so even a click that
 *   lands before React re-renders cannot run the action twice;
 * - ends in success (check + success words, then back to idle) or
 *   error (plain words beside the button, role="alert", staying
 *   until retried) — never silently back to idle, never stuck
 *   pending: the pending state ends in a finally, whatever happens;
 * - optional confirm question via confirmEffect: a cancelled
 *   confirm runs nothing and returns to idle.
 *
 * The action should throw on failure (api() does) and not toast its
 * own error; success toasts inside the action are fine.
 */
import { Check, Loader2 } from "lucide-react";
import { useEffect, useRef, useState, type ButtonHTMLAttributes,
  type ReactNode } from "react";
import { confirmEffect } from "../confirmEffect";
import { parseErrorShape, type ErrorShape } from "../errors";

export type ActionState = "idle" | "pending" | "success" | "error";

type Props = Omit<ButtonHTMLAttributes<HTMLButtonElement>,
  "onClick" | "onError"> & {
  action: () => Promise<unknown> | unknown;
  /** Words while pending. Defaults to "Working…". */
  pendingLabel?: ReactNode;
  /** Words on success, beside a check. Defaults to the children. */
  successLabel?: ReactNode;
  /** Ask this first; cancelling runs nothing. */
  confirm?: string;
  /** Plain words if the action fails without its own. */
  errorFallback?: string;
  /** Show the plain error beside the button (default). Turn off
   *  only when onError shows it somewhere the person is looking. */
  showError?: boolean;
  onSuccess?: () => void;
  onError?: (error: ErrorShape) => void;
  onStateChange?: (state: ActionState) => void;
  /** When this changes, a shown success/error resets to idle
   *  (for example the form text the button saves). */
  resetKey?: unknown;
};

export default function ActionButton({
  action, pendingLabel = "Working…", successLabel, confirm,
  errorFallback, showError = true, onSuccess, onError, onStateChange,
  resetKey, disabled, children, type = "button", ...rest
}: Props) {
  const [state, setState] = useState<ActionState>("idle");
  const [error, setError] = useState<ErrorShape | null>(null);
  const running = useRef(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const move = (next: ActionState) => {
    if (mounted.current) setState(next);
    onStateChange?.(next);
  };
  // A success is shown, then the button is itself again; an error
  // stays until the person retries (a failure on a timer is a
  // failure they may never have read).
  useEffect(() => {
    if (state !== "success") return;
    const timer = setTimeout(() => move("idle"), 3000);
    return () => clearTimeout(timer);
  }, [state]); // eslint-disable-line
  const firstReset = useRef(true);
  useEffect(() => {
    if (firstReset.current) { firstReset.current = false; return; }
    if (!running.current) { setError(null); move("idle"); }
  }, [resetKey]); // eslint-disable-line

  const run = async () => {
    if (running.current || disabled) return;  // the double-click guard
    running.current = true;
    setError(null);
    move("pending");
    try {
      if (confirm) {
        const done = await confirmEffect({
          confirm, effect: action, errorFallback });
        if (done.status === "cancelled") { move("idle"); return; }
        if (done.status === "error") throw done.error;
      } else {
        await action();
      }
      move("success");
      onSuccess?.();
    } catch (e) {
      const shape = parseErrorShape(e, errorFallback);
      if (mounted.current) setError(shape);
      move("error");
      onError?.(shape);
    } finally {
      running.current = false;
    }
  };

  return (
    <>
      <button {...rest} type={type}
        disabled={disabled || state === "pending"}
        aria-busy={state === "pending" || undefined}
        data-action-state={state}
        onClick={() => { void run(); }}>
        {state === "pending" ? (
          <><Loader2 aria-hidden
            className="size-4 animate-spin motion-reduce:animate-none" />
            {pendingLabel}</>
        ) : state === "success" ? (
          <><Check aria-hidden className="size-4" />
            {successLabel ?? children}</>
        ) : children}
      </button>
      {state === "error" && error && showError && (
        <span role="alert" className="text-xs font-medium text-rose-700">
          {error.userMessage}
        </span>
      )}
    </>
  );
}
