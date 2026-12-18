import type { ReactNode } from "react";
import { useApi } from "../api";
import Setup, { type SetupStatus } from "../pages/Setup";
import { LoadError, Spinner } from "./ui";
import { BUNDLE_BUILD } from "../build";

/** Shows first-run setup until the candidate has finished it; then the app itself. */
export default function Gate({ children }: { children: ReactNode }) {
  const { data, error, reload } = useApi<SetupStatus>("/setup", 15000);
  if (error && !data) return (
    <div className="grid h-screen place-items-center p-6">
      <LoadError title="Visaly could not start" error={error} onRetry={reload} />
    </div>);
  if (!data) return <div className="grid h-screen place-items-center"><Spinner /></div>;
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
    return <>{banner}<Setup status={data} reload={reload} /></>;
  return <>{banner}{children}</>;
}
