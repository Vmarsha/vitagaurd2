import React, { useState, useEffect, lazy, Suspense } from 'react';
import { NavigationPage, ClinicalAlert, Patient, LiveSensorData, ClinicalInputData } from './types';
import { VitaGuardAPI, vitaGuardStore, persistPatient, restorePatient } from './services/api';

// Layout Components
import { Sidebar } from './components/layout/Sidebar';
import { Header } from './components/layout/Header';
import { ClinicalAlertBanner } from './components/common/ClinicalAlertBanner';

// Modals
import { AcknowledgeModal } from './components/modals/AcknowledgeModal';
import { APIGuideModal } from './components/modals/APIGuideModal';
import { AdmitPatientModal } from './components/modals/AdmitPatientModal';

// Login
import { LoginPage } from './pages/LoginPage';
import { useAuth, getAuthStatus, logout } from './services/auth';

// Pages are loaded on demand, so the first page appears faster
const named = <K extends string>(loader: () => Promise<Record<K, React.ComponentType<any>>>, name: K) =>
  lazy(() => loader().then((m) => ({ default: m[name] })));
const OverviewPage = named(() => import('./pages/OverviewPage'), 'OverviewPage');
const LiveMonitoringPage = named(() => import('./pages/LiveMonitoringPage'), 'LiveMonitoringPage');
const PatientsPage = named(() => import('./pages/PatientsPage'), 'PatientsPage');
const VitalsEntryPage = named(() => import('./pages/VitalsEntryPage'), 'VitalsEntryPage');
const AIAnalysisPage = named(() => import('./pages/AIAnalysisPage'), 'AIAnalysisPage');
const DeteriorationPage = named(() => import('./pages/DeteriorationPage'), 'DeteriorationPage');
const ExplainableRiskPage = named(() => import('./pages/ExplainableRiskPage'), 'ExplainableRiskPage');
const ClinicalAlertsPage = named(() => import('./pages/ClinicalAlertsPage'), 'ClinicalAlertsPage');
const HospitalTransfersPage = named(() => import('./pages/HospitalTransfersPage'), 'HospitalTransfersPage');
const AlertHistoryPage = named(() => import('./pages/AlertHistoryPage'), 'AlertHistoryPage');
const DoctorsPage = named(() => import('./pages/DoctorsPage'), 'DoctorsPage');
const UsersPage = named(() => import('./pages/UsersPage'), 'UsersPage');

/** Shows the login page until someone signs in (unless logins are turned off). */
export default function App() {
  const { user } = useAuth();
  const [authEnabled, setAuthEnabled] = useState<boolean | null>(null);
  useEffect(() => {
    getAuthStatus().then((s) => setAuthEnabled(s.auth_enabled)).catch(() => setAuthEnabled(true));
  }, []);
  if (authEnabled === null) {
    return <div className="h-screen flex items-center justify-center text-sm text-stone-500">Loading VitaGuard…</div>;
  }
  if (authEnabled && !user) return <LoginPage />;
  return <Dashboard />;
}

function Dashboard() {
  const { user } = useAuth();
  // Navigation State & History Stack
  const [currentPage, setCurrentPage] = useState<NavigationPage>('overview');
  const [pageHistory, setPageHistory] = useState<NavigationPage[]>([]);
  // Remember the selected patient across page refreshes
  const [selectedPatientId, setSelectedPatientId] = useState<string>(() => restorePatient() || 'PT-101');
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState<boolean>(false);
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState<boolean>(false);

  // Modals State
  const [activeAcknowledgeAlert, setActiveAcknowledgeAlert] = useState<ClinicalAlert | null>(null);
  const [isAPIGuideOpen, setIsAPIGuideOpen] = useState<boolean>(false);
  const [isAdmitModalOpen, setIsAdmitModalOpen] = useState<boolean>(false);

  // Application Data State (Subscribed to store)
  const [storeState, setStoreState] = useState(() => vitaGuardStore.getState());

  useEffect(() => {
    // Subscribe to state store changes
    const unsubscribe = vitaGuardStore.subscribe(() => {
      setStoreState({ ...vitaGuardStore.getState() });
    });
    return unsubscribe;
  }, []);

  // Load saved data from the backend on page load, then keep it in sync.
  useEffect(() => {
    VitaGuardAPI.loadDashboardState();
    const timer = setInterval(() => VitaGuardAPI.loadDashboardState(), 5000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    if (selectedPatientId) persistPatient(selectedPatientId);
  }, [selectedPatientId]);

  const {
    patients,
    liveSensors,
    clinicalInputs,
    aiAnalysis,
    deterioration,
    explainableRisk,
    alerts,
    doctors,
    metrics,
  } = storeState;

  // Unacknowledged critical alert for global emergency top banner
  const criticalUnackedAlert = alerts.find(
    (a) => a.riskLevel === 'CRITICAL' && a.ackStatus !== 'ACKNOWLEDGED'
  );

  // Handlers
  const handleAcknowledgeSubmit = async (alertId: string, doctorName: string, note: string) => {
    await VitaGuardAPI.acknowledgeAlert(alertId, doctorName, note);
  };

  const handleUpdateSensor = async (patientId: string, data: Partial<LiveSensorData>) => {
    await VitaGuardAPI.updateLiveSensor(patientId, data);
  };

  const handleSubmitClinicalEntry = async (entry: ClinicalInputData) => {
    try {
      await VitaGuardAPI.submitClinicalVitals(entry);
      return true;
    } catch (err) {
      console.error(err);
      window.alert(
        `${err instanceof Error ? err.message : 'Could not save vitals'}\n\n` +
        'Check that the backend is running and the patient is admitted.'
      );
      return false;
    }
  };

  const handleOpenAcknowledge = (alert: ClinicalAlert) => {
    setActiveAcknowledgeAlert(alert);
  };

  const handleCloseAcknowledge = () => {
    setActiveAcknowledgeAlert(null);
  };

  const handleAdmitPatient = async (newPatient: Patient, pairedDeviceId?: string) => {
    await VitaGuardAPI.admitPatient(newPatient, pairedDeviceId);
    setSelectedPatientId(newPatient.id);
    setIsAdmitModalOpen(false);
  };

  // Close mobile sidebar upon page change and track navigation history
  const handlePageChange = (page: NavigationPage) => {
    if (page !== currentPage) {
      setPageHistory((prev) => [...prev, currentPage]);
      setCurrentPage(page);
    }
    setIsMobileSidebarOpen(false);
  };

  // Go back to the previous page in navigation history
  const handleGoBack = () => {
    if (pageHistory.length > 0) {
      const prev = pageHistory[pageHistory.length - 1];
      setPageHistory((prevHistory) => prevHistory.slice(0, -1));
      setCurrentPage(prev);
    } else {
      setCurrentPage('overview');
    }
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#F8F9F5] text-[#2D312B] font-sans select-none">
      {/* 1. Left Clinical Navigation Sidebar */}
      <Sidebar
        currentPage={currentPage}
        onNavigate={handlePageChange}
        activeAlertCount={metrics.activeAlerts}
        isCollapsed={isSidebarCollapsed}
        onToggleCollapse={() => setIsSidebarCollapsed(!isSidebarCollapsed)}
        isMobileOpen={isMobileSidebarOpen}
        onCloseMobile={() => setIsMobileSidebarOpen(false)}
        onOpenAPIGuide={() => setIsAPIGuideOpen(true)}
        isAdmin={user?.role === 'admin'}
      />

      {/* 2. Main Content View Area */}
      <div className="flex-1 flex flex-col min-w-0 h-full overflow-hidden bg-[#F8F9F5]">
        {/* Top Header with Dynamic Back Navigation */}
        <Header
          currentPage={currentPage}
          onNavigate={handlePageChange}
          onToggleMobileSidebar={() => setIsMobileSidebarOpen(!isMobileSidebarOpen)}
          activeAlertCount={metrics.activeAlerts}
          onOpenAlerts={() => handlePageChange('clinical-alerts')}
          onOpenAPIGuide={() => setIsAPIGuideOpen(true)}
          activePatientCount={patients.length}
          iotNodesOnline={metrics.iotNodesOnline}
          currentUser={user}
          onLogout={() => { logout(); window.location.reload(); }}
          totalIotNodes={metrics.totalIotNodes}
          isCleanMode={storeState.isCleanMode}
          onToggleMode={() => vitaGuardStore.toggleMode()}
          onOpenAdmitModal={() => setIsAdmitModalOpen(true)}
          canGoBack={currentPage !== 'overview' || pageHistory.length > 0}
          onGoBack={handleGoBack}
        />

        {/* Global Critical Alert Banner if any ICU-tier alert is unacknowledged */}
        {criticalUnackedAlert && (
          <ClinicalAlertBanner
            criticalAlerts={[criticalUnackedAlert]}
            onQuickAck={(alert) => handleOpenAcknowledge(alert)}
            onViewAlerts={() => {
              setSelectedPatientId(criticalUnackedAlert.patientId);
              handlePageChange('clinical-alerts');
            }}
          />
        )}

        {/* Scrollable Page Body */}
        {!storeState.isCleanMode && (
          <div className="px-4 py-2 bg-amber-100 border-b border-amber-300 text-amber-900 text-xs font-semibold text-center">
            DEMO DATA — the patients and readings on screen are simulated, not from the VitaGuard backend.
            <button onClick={() => vitaGuardStore.toggleMode()} className="ml-2 underline">Switch to live data</button>
          </div>
        )}
        <main className="flex-1 overflow-y-auto p-4 sm:p-6 lg:p-8 bg-[#F8F9F5]">
          <div className="max-w-7xl mx-auto">
            <Suspense fallback={<div className="py-16 text-center text-sm text-stone-400">Loading…</div>}>
            {/* Page 1: OVERVIEW */}
            {currentPage === 'overview' && (
              <OverviewPage
                metrics={metrics}
                patients={patients}
                alerts={alerts}
                deteriorationMap={deterioration}
                onNavigate={handlePageChange}
                onSelectPatient={setSelectedPatientId}
                onOpenAcknowledge={handleOpenAcknowledge}
              />
            )}

            {/* Page 2: LIVE MONITORING */}
            {currentPage === 'live-monitoring' && (
              <LiveMonitoringPage
                patients={patients}
                selectedPatientId={selectedPatientId}
                onSelectPatient={setSelectedPatientId}
                liveSensors={liveSensors}
                clinicalInputs={clinicalInputs}
                onNavigate={handlePageChange}
                onOpenAdmitModal={() => setIsAdmitModalOpen(true)}
                onUpdateSensor={handleUpdateSensor}
              />
            )}

            {/* Page 3: PATIENTS */}
            {currentPage === 'patients' && (
              <PatientsPage
                patients={patients}
                doctors={doctors}
                onSelectPatient={setSelectedPatientId}
                onNavigate={handlePageChange}
                onAdmitPatient={handleAdmitPatient}
              />
            )}

            {/* Page 4: PATIENT AND VITALS ENTRY */}
            {currentPage === 'vitals-entry' && (
              <VitalsEntryPage
                patients={patients}
                selectedPatientId={selectedPatientId}
                onSelectPatient={setSelectedPatientId}
                liveSensors={liveSensors}
                clinicalInputs={clinicalInputs}
                onSubmitEntry={handleSubmitClinicalEntry}
                onUpdateLiveSensor={handleUpdateSensor}
                onNavigate={handlePageChange}
              />
            )}

            {/* Page 5: AI ANALYSIS */}
            {currentPage === 'ai-analysis' && (
              <AIAnalysisPage
                patients={patients}
                selectedPatientId={selectedPatientId}
                onSelectPatient={setSelectedPatientId}
                aiAnalysisMap={aiAnalysis}
                onNavigate={handlePageChange}
              />
            )}

            {/* Page 6: DETERIORATION ANALYSIS */}
            {currentPage === 'deterioration' && (
              <DeteriorationPage
                patients={patients}
                selectedPatientId={selectedPatientId}
                onSelectPatient={setSelectedPatientId}
                deteriorationMap={deterioration}
                onNavigate={handlePageChange}
              />
            )}

            {/* Page 7: EXPLAINABLE RISK */}
            {currentPage === 'explainable-risk' && (
              <ExplainableRiskPage
                patients={patients}
                selectedPatientId={selectedPatientId}
                onSelectPatient={setSelectedPatientId}
                explainableRiskMap={explainableRisk}
                onNavigate={handlePageChange}
              />
            )}

            {/* Page 8: CLINICAL ALERTS */}
            {currentPage === 'clinical-alerts' && (
              <ClinicalAlertsPage
                alerts={alerts}
                patients={patients}
                doctors={doctors}
                onOpenAcknowledge={handleOpenAcknowledge}
                onNavigate={handlePageChange}
                onSelectPatient={setSelectedPatientId}
              />
            )}

            {/* Page 9: HOSPITAL TRANSFERS & ESCALATION NETWORK */}
            {currentPage === 'hospital-transfers' && (
              <HospitalTransfersPage patients={patients} />
            )}

            {/* Page 10: ALERT HISTORY */}
            {currentPage === 'alert-history' && (
              <AlertHistoryPage alerts={alerts} />
            )}

            {/* Page 10: DOCTORS */}
            {currentPage === 'doctors' && (
              <DoctorsPage
                doctors={doctors}
                patients={patients}
                onSelectPatient={setSelectedPatientId}
                onNavigate={handlePageChange}
              />
            )}

            {/* Admin: staff accounts and audit log */}
            {currentPage === 'users' && user?.role === 'admin' && <UsersPage />}
            </Suspense>
          </div>
        </main>
      </div>

      {/* Global Admit Patient Modal */}
      <AdmitPatientModal
        isOpen={isAdmitModalOpen}
        onClose={() => setIsAdmitModalOpen(false)}
        onAdmit={handleAdmitPatient}
        doctors={doctors}
      />

      {/* Doctor Acknowledgement Modal */}
      <AcknowledgeModal
        alert={activeAcknowledgeAlert}
        doctors={doctors}
        onClose={handleCloseAcknowledge}
        onConfirm={handleAcknowledgeSubmit}
      />

      {/* FastAPI Architecture & Integration Guide Modal */}
      <APIGuideModal
        isOpen={isAPIGuideOpen}
        onClose={() => setIsAPIGuideOpen(false)}
      />
    </div>
  );
}

