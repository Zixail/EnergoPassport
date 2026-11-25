import { Route, Routes } from 'react-router-dom';
import { AppLayout } from './components/layout/AppLayout';
import { AdminPage } from './pages/AdminPage';
import { AnomaliesPage } from './pages/AnomaliesPage';
import { ComparePage } from './pages/ComparePage';
import { MaintenancePage } from './pages/MaintenancePage';
import { NotFoundPage } from './pages/NotFoundPage';
import { OverviewPage } from './pages/OverviewPage';
import { ReadingsPage } from './pages/ReadingsPage';
import { RegistryPage } from './pages/RegistryPage';
import { RoundsPage } from './pages/RoundsPage';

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
