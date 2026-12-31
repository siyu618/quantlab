import { Route, Routes } from 'react-router-dom';
import { ErrorBoundary } from './components/ErrorBoundary';
import { Shell } from './components/Layout';
import AccountDetailPage from './pages/AccountDetailPage';
import AssistantWorkspacePage from './pages/AssistantWorkspacePage';
import JobsPage from './pages/JobsPage';
import AlphaLibraryPage, { FactorComparePage } from './pages/AlphaLibraryPage';
import DataCenterPage from './pages/DataCenterPage';
import ExperimentsPage, { ExperimentComparePage, ExperimentDetailPage } from './pages/ExperimentsPage';
import FactorDetailPage from './pages/FactorDetailPage';
import ForwardPage from './pages/ForwardPage';
import HealthPage from './pages/HealthPage';
import NotFoundPage from './pages/NotFoundPage';
import OperationsPage from './pages/OperationsPage';
import OverviewPage from './pages/OverviewPage';
import PapersPage, { PaperDetailPage } from './pages/PapersPage';
import PaperPage from './pages/PaperPage';
import ResearchPage from './pages/ResearchPage';
import SettingsPage from './pages/SettingsPage';

export default function App() {
  return (
    <Routes>
      <Route element={<Shell />}>
        <Route index element={<ErrorBoundary><OverviewPage /></ErrorBoundary>} />
        <Route path="assistant" element={<ErrorBoundary><AssistantWorkspacePage /></ErrorBoundary>} />
        <Route path="jobs" element={<ErrorBoundary><JobsPage /></ErrorBoundary>} />
        <Route path="jobs/:jobId" element={<ErrorBoundary><JobsPage /></ErrorBoundary>} />
        <Route path="paper" element={<ErrorBoundary><PaperPage /></ErrorBoundary>} />
        <Route path="paper/accounts/:accountId" element={<ErrorBoundary><AccountDetailPage /></ErrorBoundary>} />
        <Route path="forward" element={<ErrorBoundary><ForwardPage /></ErrorBoundary>} />
        <Route path="research" element={<ErrorBoundary><ResearchPage /></ErrorBoundary>} />
        <Route path="alpha-library" element={<ErrorBoundary><AlphaLibraryPage /></ErrorBoundary>} />
        <Route path="alpha-library/compare" element={<ErrorBoundary><FactorComparePage /></ErrorBoundary>} />
        <Route path="alpha-library/factors/:factorId" element={<ErrorBoundary><FactorDetailPage /></ErrorBoundary>} />
        <Route path="experiments" element={<ErrorBoundary><ExperimentsPage /></ErrorBoundary>} />
        <Route path="experiments/compare" element={<ErrorBoundary><ExperimentComparePage /></ErrorBoundary>} />
        <Route path="experiments/:runId" element={<ErrorBoundary><ExperimentDetailPage /></ErrorBoundary>} />
        <Route path="papers" element={<ErrorBoundary><PapersPage /></ErrorBoundary>} />
        <Route path="papers/:paperId" element={<ErrorBoundary><PaperDetailPage /></ErrorBoundary>} />
        <Route path="data-center" element={<ErrorBoundary><DataCenterPage /></ErrorBoundary>} />
        <Route path="operations" element={<ErrorBoundary><OperationsPage /></ErrorBoundary>} />
        <Route path="settings" element={<ErrorBoundary><SettingsPage /></ErrorBoundary>} />
        <Route path="health" element={<ErrorBoundary><HealthPage /></ErrorBoundary>} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
