import type { ReactNode } from "react";
import { useApi } from "../api";
import Setup, { type SetupStatus } from "../pages/Setup";
import { LoadError, Spinner } from "./ui";

/** Shows first-run setup until the candidate has finished it; then the app itself. */
export default function Gate({ children }: { children: ReactNode }) {
  const { data, error, reload } = useApi<SetupStatus>("/setup", 15000);
  if (error && !data) return (
    <div className="grid h-screen place-items-center p-6">
      <LoadError title="Visaly could not start" error={error} onRetry={reload} />
    </div>);
  if (!data) return <div className="grid h-screen place-items-center"><Spinner /></div>;
  if (!data.done && !data.skipped) return <Setup status={data} reload={reload} />;
  return <>{children}</>;
}
