import { Navigate, Route, Routes } from 'react-router';
import { lazy, Suspense } from 'react';
import { AnalysisLayout } from './components/layout/AnalysisLayout';
import { AppShell } from './components/layout/AppShell';
import { Overview } from './pages/Overview';

const Heatmap = lazy(() => import('./pages/RiskHeatmap'));
const Investigation = lazy(() => import('./pages/AccountInvestigation'));
const Comparison = lazy(() => import('./pages/CrossBankComparison'));
const Evaluation = lazy(() => import('./pages/PerformanceEvaluation'));
const Audit = lazy(() => import('./pages/AuditLog'));

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route path="dashboard" element={<Overview />} />
        <Route path="investigation" element={<Navigate to="/heatmap" replace />} />
        <Route element={<Suspense fallback={<p className="page" role="status">Loading analysis…</p>}><AnalysisLayout /></Suspense>}>
          <Route path="heatmap" element={<Heatmap />} />
          <Route path="investigation/:accountId" element={<Investigation />} />
          <Route path="comparison" element={<Comparison />} />
          <Route path="evaluation" element={<Evaluation />} />
          <Route path="audit" element={<Audit />} />
        </Route>
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Route>
    </Routes>
  );
}
