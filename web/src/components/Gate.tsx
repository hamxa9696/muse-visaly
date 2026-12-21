import { Suspense, lazy, type ReactNode } from "react";
import { useApi } from "../api";
import type { SetupStatus } from "../pages/Setup";

// Bit82 F4: set-up is the largest page and only a first-run visitor
// needs it, so it loads as its own chunk instead of swelling the
// main bundle every returning user downloads from the local server.
const Setup = lazy(() => import("../pages/Setup"));
import { LoadError, Spinner } from "./ui";
import { BUNDLE_BUILD } from "../build";

/** Shows first-run setup until the candidate has finished it; then the app itself. */
export default function Gate({ children }: { children: ReactNode }) {
  const { data, error, reload } = useApi<SetupStatus>("/setup", 15000);
  if (error && !data) return (
    <div className="grid h-screen place-items-center p-6">
      <LoadError title="Visaly could not start" error={error} onRetry={reload} />
    </div>);
  if (!data) return (
    <div className="grid h-screen place-items-center p-6">
      <p className="flex items-center gap-2 text-sm text-muted" role="status">
        <Spinner label="Visaly is checking" />
        Visaly is checking this computer and your set-up… this can take a few seconds.
      </p>
    </div>);
  const mismatch = data.server_build && data.server_build !== BUNDLE_BUILD;
  const banner = mismatch ? (
    <div role="alert" className="bg-amber-50 px-4 py-3 text-sm text-amber-900">
      This page is build {BUNDLE_BUILD} but the Visaly answering it is
      build {data.server_build} — an older copy is still running.
      Close Visaly completely and open it again so only the newest
      copy answers, then{" "}
      <button type="button" className="font-semibold underline"
        onClick={() => window.location.reload()}>refresh this page</button>.
    </div>) : null;
  if (!data.done && !data.skipped)
    return <>{banner}<Suspense fallback={(
      <div className="grid h-screen place-items-center p-6">
        <p className="flex items-center gap-2 text-sm text-muted" role="status">
          <Spinner label="Loading set-up" />Loading set-up…
        </p>
      </div>)}><Setup status={data} reload={reload} /></Suspense></>;
  return <>{banner}{children}</>;
}
