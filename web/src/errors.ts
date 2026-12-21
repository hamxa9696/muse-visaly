/** Shared error shape (bit83 workstream C).
 *
 * The backend sends { code, userMessage, detail }: `code` is a stable
 * machine name (never shown), `userMessage` is the plain sentence to
 * show, and `detail` is the same plain string older bundles read.
 * parseErrorShape accepts that shape plus every older shape Visaly
 * has sent (a bare detail string, a validation list, a dict, an
 * Error, nothing) and always returns the shared shape with plain
 * words — never "[object Object]", never blank.
 */

export type ErrorShape = {
  code: string;
  userMessage: string;
  detail: string;
};

const PLAIN_FALLBACK = "Something went wrong. Try again.";
const TECHNICAL_KEYS = new Set(["type", "code", "status", "status_code",
  "loc", "ctx", "url", "input", "stack"]);
const MESSAGE_KEYS = ["userMessage", "detail", "message", "msg", "error", "reason",
  "description", "title", "summary"] as const;

function asSentence(text: string): string {
  return /[.!?…]$/.test(text) ? text : `${text}.`;
}

function humanField(key: string): string {
  const words = key.replace(/[_-]+/g, " ")
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2").trim().toLowerCase();
  return words ? words[0].toUpperCase() + words.slice(1) : "";
}

/** The field a validation error is about, from a FastAPI-style
 *  `loc` path (["body", "email"] -> "Email"); "" when there is none. */
function locField(loc: unknown): string {
  if (!Array.isArray(loc)) return "";
  const parts = loc.filter((p): p is string => typeof p === "string")
    .filter((p) => !["body", "query", "path", "header", "cookie"].includes(p))
    .map(humanField).filter(Boolean);
  return parts.join(" ");
}

function plainPart(value: unknown, depth: number, seen: Set<object>): string {
  if (value == null || depth > 5) return "";
  if (typeof value === "string") {
    const text = value.replace(/\[object Object\]/g, " ").replace(/\s+/g, " ").trim();
    return ["", "null", "undefined"].includes(text.toLowerCase()) ? "" : text;
  }
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "";
  if (typeof value === "boolean" || typeof value === "bigint") return String(value);
  if (typeof value !== "object") return "";
  if (seen.has(value)) return "";
  seen.add(value);
  try {
    if (value instanceof Error) {
      return plainPart(value.message, depth + 1, seen)
        || plainPart((value as { detail?: unknown }).detail, depth + 1, seen)
        || plainPart((value as { cause?: unknown }).cause, depth + 1, seen);
    }
    if (Array.isArray(value)) {
      const parts = [...new Set(value
        .map((item) => plainPart(item, depth + 1, seen)).filter(Boolean))];
      return parts.map(asSentence).join(" ");
    }
    const record = value as Record<string, unknown>;
    // One validation error: { loc: ["body", "email"], msg: "...", type: "..." }
    const said = plainPart(record.msg ?? record.message, depth + 1, seen);
    if (said && "loc" in record) {
      const field = locField(record.loc);
      return field ? `${field}: ${said}` : said;
    }
    for (const key of MESSAGE_KEYS) {
      if (key in record) {
        const text = plainPart(record[key], depth + 1, seen);
        if (text) return text;
      }
    }
    // A field-by-field object: { email: ["..."], name: "..." }
    const parts: string[] = [];
    for (const [key, item] of Object.entries(record)) {
      if (TECHNICAL_KEYS.has(key)) continue;
      const text = plainPart(item, depth + 1, seen);
      if (text) parts.push(asSentence(`${humanField(key)}: ${text}`));
    }
    return [...new Set(parts)].join(" ");
  } finally {
    seen.delete(value);
  }
}

/** Any error shape — a plain string, a list of validation errors, an
 *  object with detail/message/msg/error, a field-by-field object, an
 *  Error, or nothing at all — as one plain sentence a person can read.
 *  Never "[object Object]", never blank: `fallback` speaks instead. */
export function plainError(value: unknown, fallback: string = PLAIN_FALLBACK): string {
  return plainPart(value, 0, new Set())
    || plainPart(fallback, 0, new Set())
    || PLAIN_FALLBACK;
}

const CODE_OK = /^[a-z][a-z0-9_.-]*$/i;

function cleanCode(value: unknown, status?: number): string {
  const text = typeof value === "string" ? value.trim().toLowerCase() : "";
  if (CODE_OK.test(text)) return text;
  return status ? `http_${status}` : "unknown_error";
}

/** Any error value as the shared { code, userMessage, detail } shape.
 *  `detail` mirrors `userMessage` unless the sender gave a separate
 *  plain detail, so old and new readers see the same words. */
export function parseErrorShape(
  value: unknown,
  fallback: string = PLAIN_FALLBACK,
  status?: number,
): ErrorShape {
  const record = value && typeof value === "object"
    ? value as Record<string, unknown> : null;
  // A shaped body, or an Error carrying the shape as properties.
  const nested = record && record.detail && typeof record.detail === "object"
    ? record.detail as Record<string, unknown> : null;
  const source = nested && ("userMessage" in nested || "code" in nested)
    ? nested : record;
  const userMessage = plainError(
    source?.userMessage ?? source?.detail ?? value, fallback);
  const detail = plainError(source?.detail, userMessage);
  return {
    code: cleanCode(source?.code, status
      ?? (typeof source?.status === "number" ? source.status : undefined)),
    userMessage,
    detail,
  };
}

/** An Error that also carries the shared shape, so catch sites can
 *  read .code/.userMessage/.detail without re-parsing. Its message
 *  is the userMessage: existing `(e as Error).message` toasts keep
 *  showing plain words. */
export class VisalyError extends Error implements ErrorShape {
  code: string;
  userMessage: string;
  detail: string;
  status?: number;
  constructor(shape: ErrorShape, status?: number) {
    super(shape.userMessage);
    this.name = "VisalyError";
    this.code = shape.code;
    this.userMessage = shape.userMessage;
    this.detail = shape.detail;
    this.status = status;
  }
}
