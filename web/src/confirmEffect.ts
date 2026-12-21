/** Ask first, then act — with every ending named (bit83).
 *
 * confirmEffect is the one path for "are you sure?" actions: it asks,
 * runs the effect only on a yes, and resolves to exactly one of
 * confirmed / cancelled / error. It never throws and never claims
 * success it did not see: a cancelled confirm runs nothing, and a
 * failed effect comes back as the shared plain error shape for the
 * caller to show. Callers must handle all three endings.
 */
import { parseErrorShape, type ErrorShape } from "./errors";

export type ConfirmEffectResult<T> =
  | { status: "confirmed"; value: T }
  | { status: "cancelled" }
  | { status: "error"; error: ErrorShape };

export type ConfirmEffectOptions<T> = {
  /** The question, or a function answering it (sync or async). */
  confirm: string | (() => boolean | Promise<boolean>);
  /** Runs only after a yes. Its result is the confirmed value. */
  effect: () => Promise<T> | T;
  /** How to ask when `confirm` is a string. Defaults to the
   *  browser's own confirm box; tests and custom dialogs pass
   *  their own. With no way to ask, the answer is no — an action
   *  that needed a yes never runs unasked. */
  ask?: (question: string) => boolean | Promise<boolean>;
  /** Plain words if the effect fails without its own. */
  errorFallback?: string;
};

function defaultAsk(question: string): boolean {
  return typeof window !== "undefined"
    && typeof window.confirm === "function"
    && window.confirm(question);
}

export async function confirmEffect<T>(
  options: ConfirmEffectOptions<T>,
): Promise<ConfirmEffectResult<T>> {
  let yes: boolean;
  try {
    yes = typeof options.confirm === "function"
      ? await options.confirm()
      : await (options.ask ?? defaultAsk)(options.confirm);
  } catch (e) {
    return { status: "error",
      error: parseErrorShape(e, options.errorFallback
        ?? "That could not be confirmed. Nothing was changed.") };
  }
  if (!yes) return { status: "cancelled" };
  try {
    return { status: "confirmed", value: await options.effect() };
  } catch (e) {
    return { status: "error",
      error: parseErrorShape(e, options.errorFallback) };
  }
}
