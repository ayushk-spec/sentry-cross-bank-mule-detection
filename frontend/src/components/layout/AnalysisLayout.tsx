import { Outlet } from 'react-router';

/** Shared frame for the analysis pages; page navigation lives in the top header (AppShell). */
export function AnalysisLayout() {
  return <div className="analysis-shell">
    <div className="analysis-content"><Outlet /></div>
  </div>;
}
