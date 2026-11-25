import { lazy } from 'react';
import { Route, Routes } from 'react-router-dom';
import { AppLayout } from './components/layout/AppLayout';

// Страницы грузятся по мере перехода, чтобы первый экран открывался быстрее
const OverviewPage = lazy(() => import('./pages/OverviewPage').then((m) => ({ default: m.OverviewPage })));
const RegistryPage = lazy(() => import('./pages/RegistryPage').then((m) => ({ default: m.RegistryPage })));
const ReadingsPage = lazy(() => import('./pages/ReadingsPage').then((m) => ({ default: m.ReadingsPage })));
const AnomaliesPage = lazy(() => import('./pages/AnomaliesPage').then((m) => ({ default: m.AnomaliesPage })));
const ComparePage = lazy(() => import('./pages/ComparePage').then((m) => ({ default: m.ComparePage })));
const MaintenancePage = lazy(() =>
  import('./pages/MaintenancePage').then((m) => ({ default: m.MaintenancePage })),
);
const AdminPage = lazy(() => import('./pages/AdminPage').then((m) => ({ default: m.AdminPage })));
const RoundsPage = lazy(() => import('./pages/RoundsPage').then((m) => ({ default: m.RoundsPage })));
const NotFoundPage = lazy(() => import('./pages/NotFoundPage').then((m) => ({ default: m.NotFoundPage })));

export function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<OverviewPage />} />
        <Route path="offices" element={<RegistryPage />} />
        <Route path="offices/:officeId" element={<RegistryPage />} />
        <Route path="readings" element={<ReadingsPage />} />
        <Route path="anomalies" element={<AnomaliesPage />} />
        <Route path="compare" element={<ComparePage />} />
        <Route path="maintenance" element={<MaintenancePage />} />
        <Route path="admin" element={<AdminPage />} />
        <Route path="rounds" element={<RoundsPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

export default App;
