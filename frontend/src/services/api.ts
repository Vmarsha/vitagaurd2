import {
  Patient,
  LiveSensorData,
  ClinicalInputData,
  AIAnalysisData,
  DeteriorationData,
  ExplainableRiskData,
  ClinicalAlert,
  Doctor,
  OverviewMetrics,
  AlertAckStatus,
} from '../types';
import {
  INITIAL_PATIENTS,
  INITIAL_LIVE_SENSOR_DATA,
  INITIAL_CLINICAL_INPUTS,
  INITIAL_AI_ANALYSIS,
  INITIAL_DETERIORATION_DATA,
  INITIAL_EXPLAINABLE_RISK,
  INITIAL_CLINICAL_ALERTS,
  INITIAL_DOCTORS,
  INITIAL_OVERVIEW_METRICS,
} from './mockData';

const rawEnvUrl: string =
  (typeof import.meta !== 'undefined' && (import.meta as Record<string, any>).env?.VITE_API_BASE_URL) || '';

export const API_BASE_URL: string = rawEnvUrl
  ? (rawEnvUrl.endsWith('/api/v1') ? rawEnvUrl : rawEnvUrl.replace(/\/+$/, '') + '/api/v1')
  : '';
export const IS_API_CONNECTED = Boolean(API_BASE_URL);

export const persistPatient = (id: string) => localStorage.setItem('vg_patient', id);
export const restorePatient = (): string | null => localStorage.getItem('vg_patient');
export const persistVitals = (d: any) => localStorage.setItem('vg_vitals', JSON.stringify(d));
export const restoreVitals = (): any => {
  try { const d = localStorage.getItem('vg_vitals'); return d ? JSON.parse(d) : null; }
  catch { return null; }
};

export interface AppState {
  patients: Patient[];
  liveSensors: Record<string, LiveSensorData>;
  clinicalInputs: Record<string, ClinicalInputData>;
  aiAnalysis: Record<string, AIAnalysisData>;
  deterioration: Record<string, DeteriorationData>;
  explainableRisk: Record<string, ExplainableRiskData>;
  alerts: ClinicalAlert[];
  doctors: Doctor[];
  metrics: OverviewMetrics;
  isCleanMode: boolean;
}

class VitaGuardStore {
  isCleanMode: boolean = true;
  patients: Patient[] = [];
  liveSensors: Record<string, LiveSensorData> = {};
  clinicalInputs: Record<string, ClinicalInputData> = {};
  aiAnalysis: Record<string, AIAnalysisData> = {};
  deterioration: Record<string, DeteriorationData> = {};
  explainableRisk: Record<string, ExplainableRiskData> = {};
  alerts: ClinicalAlert[] = [];
  doctors: Doctor[] = [...INITIAL_DOCTORS];
  metrics: OverviewMetrics = {
    totalPatients: 0, stablePatients: 0, monitoringRequired: 0,
    highRiskPatients: 0, criticalPatients: 0, activeAlerts: 0,
    acknowledgedAlertsToday: 0, iotNodesOnline: 0, totalIotNodes: 0,
  };
  getState(): AppState {
    return {
      patients: this.patients, liveSensors: this.liveSensors,
      clinicalInputs: this.clinicalInputs, aiAnalysis: this.aiAnalysis,
      deterioration: this.deterioration, explainableRisk: this.explainableRisk,
      alerts: this.alerts, doctors: this.doctors,
      metrics: this.metrics, isCleanMode: this.isCleanMode,
    };
  }
  toggleMode() {
    if (this.isCleanMode) {
      this.isCleanMode = false; this.patients = [...INITIAL_PATIENTS];
      this.liveSensors = {...INITIAL_LIVE_SENSOR_DATA};
      this.clinicalInputs = {...INITIAL_CLINICAL_INPUTS};
      this.aiAnalysis = {...INITIAL_AI_ANALYSIS};
      this.deterioration = {...INITIAL_DETERIORATION_DATA};
      this.explainableRisk = {...INITIAL_EXPLAINABLE_RISK};
      this.alerts = [...INITIAL_CLINICAL_ALERTS];
      this.metrics = {...INITIAL_OVERVIEW_METRICS};
    } else {
      this.isCleanMode = true; this.patients = []; this.liveSensors = {};
      this.clinicalInputs = {}; this.aiAnalysis = {}; this.deterioration = {};
      this.explainableRisk = {}; this.alerts = [];
      this.metrics = {
        totalPatients:0, stablePatients:0, monitoringRequired:0,
        highRiskPatients:0, criticalPatients:0, activeAlerts:0,
        acknowledgedAlertsToday:0, iotNodesOnline:0, totalIotNodes:0,
      };
    }
    this.notify();
  }
  /** Replace the in-memory data with the state loaded from the backend. */
  hydrate(state: Partial<AppState>) {
    if (state.patients) this.patients = state.patients;
    if (state.liveSensors) this.liveSensors = state.liveSensors;
    if (state.clinicalInputs) this.clinicalInputs = state.clinicalInputs;
    if (state.aiAnalysis) this.aiAnalysis = state.aiAnalysis;
    if (state.deterioration) this.deterioration = state.deterioration;
    if (state.explainableRisk) this.explainableRisk = state.explainableRisk;
    if (state.alerts) this.alerts = state.alerts;
    if (state.metrics) this.metrics = state.metrics;
    if (state.doctors && state.doctors.length) this.doctors = state.doctors;
    this.notify();
  }
  private listeners: (() => void)[] = [];
  subscribe(listener: () => void) {
    this.listeners.push(listener);
    return () => { this.listeners = this.listeners.filter((l) => l !== listener); };
  }
  notify() { this.listeners.forEach((l) => l()); }
  acknowledgeAlert(alertId: string, doctorName: string, notes?: string): ClinicalAlert | null {
    const i = this.alerts.findIndex((a) => a.id === alertId);
    if (i === -1) return null;
    const u: ClinicalAlert = {
      ...this.alerts[i], ackStatus: 'ACKNOWLEDGED' as AlertAckStatus,
      emailStatus: 'ACKNOWLEDGED', acknowledgedBy: doctorName,
      acknowledgedAt: new Date().toISOString().replace('T',' ').substring(0,19)+' UTC',
      clinicalActionNote: notes || 'Clinical acknowledgement confirmed.',
    };
    this.alerts[i] = u;
    this.metrics.activeAlerts = this.alerts.filter(a => a.ackStatus==='PENDING'||a.ackStatus==='SENT').length;
    this.metrics.acknowledgedAlertsToday += 1;
    this.notify(); return u;
  }
  admitPatient(patient: Patient, pairedDeviceId: string = 'ESP32-001'): Patient {
    const idx = this.patients.findIndex((p) => p.id === patient.id);
    if (idx !== -1) { this.patients[idx] = {...this.patients[idx], ...patient}; }
    else { this.patients.unshift(patient); this.metrics.totalPatients += 1; this.metrics.stablePatients += 1; }
    if (!this.liveSensors[patient.id]) {
      this.liveSensors[patient.id] = {
        patientId: patient.id, heartRate: 74, spO2: 98.2, temperature: 37.0,
        ecgLead: 'Lead II', ecgSampleRateHz: 250, ecgRhythm: 'Sinus Rhythm',
        motionStatus: 'RESTING', fallDetected: false, deviceStatus: 'ONLINE',
        batteryLevel: 98, signalStrengthDbm: -54, latencyMs: 16,
        deviceId: pairedDeviceId || 'ESP32-001', lastUpdated: 'Just connected',
      };
    }
    this.notify(); return patient;
  }
  addClinicalEntry(entry: ClinicalInputData): void {
    this.clinicalInputs[entry.patientId] = entry;
    const i = this.patients.findIndex(p => p.id === entry.patientId);
    if (i !== -1) this.patients[i].lastUpdated = 'Just now';
    const det = this.deterioration[entry.patientId];
    if (det) {
      const nowStr = new Date().toTimeString().substring(0, 5);
      det.historicalTrends = [...det.historicalTrends.slice(-10), {
        time: nowStr,
        heartRate: this.liveSensors[entry.patientId]?.heartRate || 75,
        spO2: this.liveSensors[entry.patientId]?.spO2 || 98,
        temperature: this.liveSensors[entry.patientId]?.temperature || 37.0,
        respiratoryRate: entry.respiratoryRate, systolicBP: entry.systolicBP,
        diastolicBP: entry.diastolicBP, deteriorationIndex: det.deteriorationScore,
      }];
      det.currentValues.respRate = entry.respiratoryRate;
      det.currentValues.bloodPressure = `${entry.systolicBP}/${entry.diastolicBP} mmHg`;
      det.lastCalculated = new Date().toISOString().replace('T',' ').substring(0,19)+' UTC';
    }
    this.notify();
  }
  updateLiveSensorData(patientId: string, data: Partial<LiveSensorData>): LiveSensorData | null {
    const existing: LiveSensorData = this.liveSensors[patientId] || {
      patientId, heartRate: 0, spO2: 0, temperature: 0,
      ecgLead: 'Lead II', ecgSampleRateHz: 250, ecgRhythm: 'Sinus Rhythm',
      motionStatus: 'RESTING', fallDetected: false, deviceStatus: 'DISCONNECTED',
      batteryLevel: 100, signalStrengthDbm: -55, latencyMs: 0,
      deviceId: 'ESP32-001', lastUpdated: '',
    };
    const updated: LiveSensorData = {
      ...existing, ...data,
      lastUpdated: new Date().toISOString().replace('T',' ').substring(0,19)+' UTC',
    };
    this.liveSensors[patientId] = updated;
    const det = this.deterioration[patientId];
    if (det) {
      if (data.heartRate) det.currentValues.heartRate = data.heartRate;
      if (data.spO2) det.currentValues.spO2 = data.spO2;
      if (data.temperature) det.currentValues.temperature = data.temperature;
    }
    this.notify(); return updated;
  }
}

export const vitaGuardStore = new VitaGuardStore();

function isFreshTimestamp(ts: string | undefined): boolean {
  if (!ts) return false;
  try { return (Date.now() - new Date(ts.replace(' ','T')+'Z').getTime()) < 30000; }
  catch { return false; }
}

function mapApiToLiveSensor(patientId: string, raw: any): LiveSensorData {
  const fresh = isFreshTimestamp(raw.timestamp);
  const tempC = raw.temperature_c ?? (raw.temperature_f ? Math.round((raw.temperature_f-32)*5/9*10)/10 : null);
  const cached = restoreVitals();
  return {
    patientId,
    heartRate: (raw.heartRate > 0 ? raw.heartRate : cached?.heartRate) ?? 0,
    spO2: (raw.spO2 > 0 ? raw.spO2 : cached?.spO2) ?? 0,
    temperature: tempC != null ? Math.round(tempC*10)/10 : (cached?.temperature ?? 0),
    ecgLead: 'Lead II', ecgSampleRateHz: 250, ecgRhythm: 'Sinus Rhythm',
    motionStatus: (raw.fallDetected ? 'ACTIVE' : 'RESTING') as any,
    fallDetected: raw.fallDetected ?? false,
    deviceStatus: (fresh ? 'ONLINE' : 'OFFLINE') as any,
    batteryLevel: 98, signalStrengthDbm: -54, latencyMs: 16,
    deviceId: 'ESP32-001', lastUpdated: raw.timestamp ?? 'Unknown',
  };
}

let loadInFlight = false;

export const VitaGuardAPI = {
  /**
   * Load patients, vitals, AI results and alerts from the backend database.
   * Called on page load and every few seconds, so nothing is lost on refresh.
   * Skipped in demo mode (mock data).
   */
  async loadDashboardState(): Promise<boolean> {
    if (!IS_API_CONNECTED || !vitaGuardStore.isCleanMode || loadInFlight) return false;
    loadInFlight = true;
    try {
      const res = await fetch(`${API_BASE_URL}/dashboard/state`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const state = await res.json();
      if (vitaGuardStore.isCleanMode) vitaGuardStore.hydrate(state);
      return true;
    } catch (err) {
      console.warn('Could not load dashboard state from backend:', err);
      return false;
    } finally {
      loadInFlight = false;
    }
  },
  async getOverviewMetrics(): Promise<OverviewMetrics> {
    if (IS_API_CONNECTED) {
      const res = await fetch(`${API_BASE_URL}/overview/metrics`);
      if (!res.ok) throw new Error('Failed to fetch overview metrics');
      return res.json();
    }
    return {...vitaGuardStore.metrics};
  },
  async getPatients(riskFilter?: string, query?: string): Promise<Patient[]> {
    if (IS_API_CONNECTED) {
      const url = new URL(`${API_BASE_URL}/patients`);
      if (riskFilter && riskFilter !== 'ALL') url.searchParams.append('risk', riskFilter);
      if (query) url.searchParams.append('q', query);
      const res = await fetch(url.toString());
      if (!res.ok) throw new Error('Failed to fetch patients');
      const data: Patient[] = await res.json();
      vitaGuardStore.patients = data;
      return data;
    }
    let results = [...vitaGuardStore.patients];
    if (riskFilter && riskFilter !== 'ALL') results = results.filter(p => p.currentRisk === riskFilter);
    if (query && query.trim()) {
      const q = query.toLowerCase();
      results = results.filter(p =>
        p.name.toLowerCase().includes(q) || p.id.toLowerCase().includes(q) ||
        p.mrn.toLowerCase().includes(q) || p.assignedDoctor.toLowerCase().includes(q) ||
        p.ward.toLowerCase().includes(q));
    }
    return results;
  },
  async getPatientById(id: string): Promise<Patient | undefined> {
    if (IS_API_CONNECTED) {
      const res = await fetch(`${API_BASE_URL}/patients/${id}`);
      if (!res.ok) return undefined;
      return res.json();
    }
    return vitaGuardStore.patients.find(p => p.id === id);
  },
  async admitPatient(patient: Patient, pairedDeviceId?: string): Promise<{success: boolean; patient: Patient}> {
    const lp = vitaGuardStore.admitPatient({...patient, pairedDeviceId: pairedDeviceId || null}, pairedDeviceId);
    if (IS_API_CONNECTED) {
      try {
        await fetch(`${API_BASE_URL}/patients`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            patient_id: patient.id, name: patient.name, age: patient.age,
            gender: patient.gender, ward: patient.ward, room: patient.bed,
            device_id: pairedDeviceId || null,
          }),
        });
        await this.loadDashboardState();
      } catch (err) { console.warn('Could not sync:', err); }
    }
    persistPatient(patient.id);
    return {success: true, patient: lp};
  },
  async getLiveSensorData(patientId: string): Promise<LiveSensorData | undefined> {
    if (IS_API_CONNECTED) {
      try {
        const res = await fetch(`${API_BASE_URL}/sensors/live/${patientId}`);
        if (!res.ok) throw new Error('unavailable');
        const raw = await res.json();
        const mapped = mapApiToLiveSensor(patientId, raw);
        persistVitals(mapped);
        vitaGuardStore.liveSensors[patientId] = mapped;
        return mapped;
      } catch {
        const cached = restoreVitals();
        if (cached) return {...cached, deviceStatus: 'OFFLINE' as any};
        return vitaGuardStore.liveSensors[patientId];
      }
    }
    return vitaGuardStore.liveSensors[patientId];
  },
  async submitClinicalEntry(entry: ClinicalInputData): Promise<{success: boolean; message: string}> {
    vitaGuardStore.addClinicalEntry(entry);
    if (IS_API_CONNECTED && vitaGuardStore.isCleanMode) {
      // The form puts HR / SpO2 / temp into the live-sensor store just before
      // calling this; send them together with the clinical values.
      const s = vitaGuardStore.liveSensors[entry.patientId];
      const res = await fetch(`${API_BASE_URL}/vitals/clinical-entry`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          ...entry,
          heartRate: s?.heartRate || null,
          spO2: s?.spO2 || null,
          temperature: s?.temperature || null,
          fallDetected: s?.fallDetected ?? false,
        }),
      });
      if (!res.ok) {
        const detail = await res.text();
        throw new Error(`Backend did not save the vitals (HTTP ${res.status}): ${detail}`);
      }
      const result = await res.json();
      await this.loadDashboardState();
      return result;
    }
    return {success: true, message: `Vitals logged for ${entry.patientId}`};
  },
  async submitClinicalVitals(entry: ClinicalInputData): Promise<{success: boolean; message: string}> {
    return this.submitClinicalEntry(entry);
  },
  async updateLiveSensor(patientId: string, data: Partial<LiveSensorData>): Promise<LiveSensorData | null> {
    return vitaGuardStore.updateLiveSensorData(patientId, data);
  },
  async getAIAnalysis(patientId: string): Promise<AIAnalysisData | undefined> {
    if (IS_API_CONNECTED) {
      const res = await fetch(`${API_BASE_URL}/ai/analysis/${patientId}`);
      if (!res.ok) return undefined;
      return res.json();
    }
    return vitaGuardStore.aiAnalysis[patientId];
  },
  async getDeteriorationData(patientId: string): Promise<DeteriorationData | undefined> {
    if (IS_API_CONNECTED) {
      const res = await fetch(`${API_BASE_URL}/deterioration/${patientId}`);
      if (!res.ok) return undefined;
      return res.json();
    }
    return vitaGuardStore.deterioration[patientId];
  },
  async getExplainableRisk(patientId: string): Promise<ExplainableRiskData | undefined> {
    if (IS_API_CONNECTED) {
      const res = await fetch(`${API_BASE_URL}/ai/explain/${patientId}`);
      if (!res.ok) return undefined;
      return res.json();
    }
    return vitaGuardStore.explainableRisk[patientId];
  },
  async getClinicalAlerts(statusFilter?: string): Promise<ClinicalAlert[]> {
    if (IS_API_CONNECTED) {
      const url = new URL(`${API_BASE_URL}/alerts`);
      if (statusFilter && statusFilter !== 'ALL') url.searchParams.append('status', statusFilter);
      const res = await fetch(url.toString());
      if (!res.ok) throw new Error('Failed');
      return res.json();
    }
    if (statusFilter && statusFilter !== 'ALL')
      return vitaGuardStore.alerts.filter(a => a.ackStatus===statusFilter||a.emailStatus===statusFilter);
    return [...vitaGuardStore.alerts];
  },
  async acknowledgeAlert(alertId: string, doctorName: string, notes?: string): Promise<{success: boolean; alert: ClinicalAlert | null}> {
    const alert = vitaGuardStore.acknowledgeAlert(alertId, doctorName, notes);
    if (IS_API_CONNECTED) {
      try {
        await fetch(`${API_BASE_URL}/alerts/${alertId}/acknowledge`, {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({doctor_name: doctorName, notes}),
        });
        await this.loadDashboardState();
      } catch (err) { console.warn(err); }
    }
    return {success: true, alert};
  },
  async getDoctors(): Promise<Doctor[]> {
    if (IS_API_CONNECTED) {
      const res = await fetch(`${API_BASE_URL}/doctors`);
      if (!res.ok) throw new Error('Failed');
      return res.json();
    }
    return [...vitaGuardStore.doctors];
  },
  async getNearbyHospitals(condition?: string): Promise<any[]> {
    if (IS_API_CONNECTED) {
      const url = new URL(`${API_BASE_URL}/hospitals/nearby`);
      if (condition) url.searchParams.append('condition', condition);
      const res = await fetch(url.toString());
      if (!res.ok) throw new Error('Failed');
      return res.json();
    }
    return [];
  },
  async escalateHospitalTransfer(payload: {
    patient_id: string; target_hospital_id: string; required_treatment: string;
    justification_notes: string; attending_physician: string; transport_mode?: string;
  }): Promise<{success: boolean; transfer?: any}> {
    if (IS_API_CONNECTED) {
      const res = await fetch(`${API_BASE_URL}/transfers/escalate`, {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error('Failed');
      return res.json();
    }
    return {success: true};
  },
  async getTransfers(patientId?: string): Promise<any[]> {
    if (IS_API_CONNECTED) {
      const url = new URL(`${API_BASE_URL}/transfers`);
      if (patientId) url.searchParams.append('patient_id', patientId);
      const res = await fetch(url.toString());
      if (!res.ok) throw new Error('Failed');
      return res.json();
    }
    return [];
  },
};
