import React from 'react';
import { X, Printer, ShieldCheck, Activity, Heart, Thermometer, User, FileText, CheckCircle2 } from 'lucide-react';
import { Patient, DeteriorationData, AIAnalysisData, ClinicalAlert } from '../../types';
import { RiskBadge } from '../common/RiskBadge';
import { FACILITY_NAME } from '../../config';
import { formatLocal } from '../../services/time';

interface ClinicalReportModalProps {
  isOpen: boolean;
  onClose: () => void;
  patient: Patient;
  deterioration?: DeteriorationData;
  aiAnalysis?: AIAnalysisData;
  recentAlert?: ClinicalAlert;
}

export const ClinicalReportModal: React.FC<ClinicalReportModalProps> = ({
  isOpen,
  onClose,
  patient,
  deterioration,
  aiAnalysis,
  recentAlert,
}) => {
  if (!isOpen) return null;

  const handlePrint = () => {
    window.print();
  };

  const reportDate = formatLocal(new Date().toISOString());

  // Only values that were actually recorded are printed. 0 / missing = not measured.
  const detScore = deterioration?.deteriorationScore ?? null;
  const reasons = deterioration?.flaggedReasons ?? [];
  const base = deterioration?.baselineValues;
  const cur = deterioration?.currentValues;

  type Row = { label: string; icon: React.ReactNode; unit: string; base?: number; cur?: number; lo: number; hi: number };
  const rows: Row[] = [
    { label: 'Heart Rate', icon: <Heart className="w-3 h-3 text-red-500" />, unit: 'BPM', base: base?.heartRate, cur: cur?.heartRate, lo: 60, hi: 100 },
    { label: 'SpO₂', icon: <Activity className="w-3 h-3 text-teal-600" />, unit: '%', base: base?.spO2, cur: cur?.spO2, lo: 95, hi: 100 },
    { label: 'Temperature', icon: <Thermometer className="w-3 h-3 text-amber-500" />, unit: '°C', base: base?.temperature, cur: cur?.temperature, lo: 36.1, hi: 37.8 },
    { label: 'Respiratory Rate', icon: <Activity className="w-3 h-3 text-stone-500" />, unit: '/min', base: base?.respRate, cur: cur?.respRate, lo: 12, hi: 20 },
  ];
  const fmt = (v?: number, unit = '') => (v ? `${Number(v.toFixed(1))} ${unit}`.trim() : 'not measured');
  const status = (r: Row) => (!r.cur ? '—' : r.cur < r.lo ? 'LOW' : r.cur > r.hi ? 'HIGH' : 'IN RANGE');
  const delta = (r: Row) => (r.cur && r.base ? `${r.cur - r.base >= 0 ? '+' : ''}${(r.cur - r.base).toFixed(1)}` : '—');

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-xs animate-fadeIn overflow-y-auto print:p-0 print:bg-white print:static">
      <div
        id="clinical-report-modal"
        className="w-full max-w-3xl bg-white border border-stone-300 rounded-2xl shadow-2xl overflow-hidden text-[#2D312B] my-8 print:border-none print:shadow-none print:m-0 print:max-w-full"
      >
        {/* Modal Top Bar (Hidden in Print) */}
        <div className="px-6 py-3.5 bg-stone-50 border-b border-stone-200 flex items-center justify-between print:hidden">
          <div className="flex items-center gap-2">
            <FileText className="w-4 h-4 text-[#6B705C]" />
            <span className="text-xs font-bold uppercase tracking-wider text-stone-600">
              Patient Monitoring Summary — Print / PDF
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={handlePrint}
              className="px-3.5 py-1.5 rounded-lg bg-[#2D312B] hover:bg-[#3a3f37] text-white text-xs font-bold shadow-xs flex items-center gap-1.5 transition-all"
            >
              <Printer className="w-3.5 h-3.5 text-emerald-400" />
              <span>Print / Save PDF</span>
            </button>
            <button
              onClick={onClose}
              className="p-1.5 rounded-lg text-stone-400 hover:text-[#2D312B] hover:bg-stone-200 transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Printable Document Body */}
        <div className="p-8 space-y-6 print:p-8">
          {/* Hospital Header & Document Title */}
          <div className="border-b-2 border-stone-800 pb-4 flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div>
              <div className="flex items-center gap-2">
                <div className="w-7 h-7 rounded-lg bg-[#2D312B] text-white flex items-center justify-center font-bold text-sm">
                  V
                </div>
                <span className="font-serif italic font-bold text-xl tracking-tight text-[#2D312B]">
                  VitaGuard
                </span>
              </div>
              <p className="text-xs text-stone-500 mt-1">
                IoT patient monitoring with AI early-warning — {FACILITY_NAME}
              </p>
            </div>
            <div className="text-left md:text-right text-xs text-stone-600">
              <div className="font-bold uppercase tracking-wider text-[#2D312B]">Monitoring Summary</div>
              <div className="font-mono-data text-[11px] text-stone-500">Report Generated: {reportDate}</div>
              <div className="font-mono-data text-[11px] text-stone-500">Document ID: VG-DOC-{patient.id}-{Date.now().toString().slice(-6)}</div>
            </div>
          </div>

          {/* Patient Demographics Box */}
          <div className="p-4 rounded-xl bg-stone-50 border border-stone-200 grid grid-cols-2 sm:grid-cols-4 gap-4 text-xs">
            <div>
              <span className="text-[10px] uppercase font-mono-data text-stone-400 font-bold block">Patient Name</span>
              <span className="font-bold text-[#2D312B] text-sm">{patient.name}</span>
            </div>
            <div>
              <span className="text-[10px] uppercase font-mono-data text-stone-400 font-bold block">MRN / Patient ID</span>
              <span className="font-mono-data font-bold text-[#2D312B]">{patient.id}</span>
            </div>
            <div>
              <span className="text-[10px] uppercase font-mono-data text-stone-400 font-bold block">Age / Gender</span>
              <span className="font-medium text-[#2D312B]">{patient.age} Yrs • {patient.gender}</span>
            </div>
            <div>
              <span className="text-[10px] uppercase font-mono-data text-stone-400 font-bold block">Location</span>
              <span className="font-bold text-[#2D312B]">{patient.ward} ({patient.bed})</span>
            </div>
            <div className="col-span-2">
              <span className="text-[10px] uppercase font-mono-data text-stone-400 font-bold block">Latest AI prediction</span>
              <span className="font-medium text-[#2D312B]">{patient.primaryDiagnosis}</span>
            </div>
            <div className="col-span-2">
              <span className="text-[10px] uppercase font-mono-data text-stone-400 font-bold block">Assigned doctor</span>
              <span className="font-medium text-[#2D312B]">{patient.assignedDoctor}</span>
            </div>
          </div>

          {/* Vital Signs Comparison Table */}
          <div className="space-y-2">
            <h4 className="text-xs font-bold uppercase tracking-wider text-stone-700 flex items-center gap-1.5">
              <Activity className="w-3.5 h-3.5 text-[#6B705C]" />
              Vital Signs (recorded values only)
            </h4>
            <div className="border border-stone-200 rounded-xl overflow-hidden">
              <table className="w-full text-left text-xs">
                <thead className="bg-stone-100 text-stone-600 font-mono-data text-[10px] uppercase border-b border-stone-200">
                  <tr>
                    <th className="py-2.5 px-3">Vital Parameter</th>
                    <th className="py-2.5 px-3">Baseline (earlier reading)</th>
                    <th className="py-2.5 px-3">Latest</th>
                    <th className="py-2.5 px-3">Change</th>
                    <th className="py-2.5 px-3">Vs. normal range</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {rows.map((r) => (
                    <tr key={r.label}>
                      <td className="py-2 px-3 font-semibold flex items-center gap-1.5">{r.icon} {r.label}</td>
                      <td className="py-2 px-3 font-mono-data text-stone-500">{fmt(r.base, r.unit)}</td>
                      <td className="py-2 px-3 font-mono-data font-bold">{fmt(r.cur, r.unit)}</td>
                      <td className="py-2 px-3 font-mono-data">{delta(r)}</td>
                      <td className="py-2 px-3">
                        <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${status(r) === 'IN RANGE' ? 'bg-emerald-50 text-emerald-800' : status(r) === '—' ? 'text-stone-400' : 'bg-amber-100 text-amber-800'}`}>
                          {status(r)}
                        </span>
                      </td>
                    </tr>
                  ))}
                  <tr>
                    <td className="py-2 px-3 font-semibold">Blood Pressure</td>
                    <td className="py-2 px-3 font-mono-data text-stone-500">{base?.bloodPressure || 'not measured'}</td>
                    <td className="py-2 px-3 font-mono-data font-bold">{cur?.bloodPressure || 'not measured'}</td>
                    <td className="py-2 px-3 font-mono-data">—</td>
                    <td className="py-2 px-3 text-stone-400 text-[10px]">manual entry only</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          {/* AI Decision Support & Deterioration Score */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="p-4 rounded-xl border border-stone-200 bg-stone-50/60 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-bold uppercase tracking-wider text-stone-500">Deterioration Score</span>
                <span className="text-xs font-bold text-[#D66853]">{detScore ?? '—'} / 100</span>
              </div>
              {detScore !== null && (
                <div className="w-full bg-stone-200 rounded-full h-2">
                  <div className="bg-[#D66853] h-2 rounded-full" style={{ width: `${Math.min(100, Math.max(2, detScore))}%` }} />
                </div>
              )}
              <p className="text-[11px] text-stone-600 pt-1">
                Status: <strong className="text-[#2D312B]">{deterioration?.status || 'No readings yet'}</strong>
              </p>
              <ul className="text-[11px] text-stone-500 space-y-1 list-disc list-inside">
                {reasons.length === 0 && <li>No deterioration triggers.</li>}
                {reasons.slice(0, 4).map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            </div>

            <div className="p-4 rounded-xl border border-stone-200 bg-stone-50/60 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-bold uppercase tracking-wider text-stone-500">AI Risk Assessment</span>
                {aiAnalysis && <RiskBadge level={aiAnalysis.riskLevel} size="sm" />}
              </div>
              <div>
                <div className="text-xs font-bold text-[#2D312B]">
                  {aiAnalysis?.predictedCondition || 'No AI prediction yet'}
                </div>
                <div className="text-[11px] text-stone-500">
                  Model: Random Forest (7 features){aiAnalysis ? ` · confidence ${aiAnalysis.confidence.toFixed(1)}%` : ''}
                </div>
              </div>
              {aiAnalysis && (
                <p className="text-[11px] text-stone-600 pt-1 border-t border-stone-200">
                  Suggested action: <strong>{aiAnalysis.recommendedAction}</strong>
                </p>
              )}
            </div>
          </div>

          {/* Clinical Sign-Off & Attending Verification */}
          <div className="p-4 rounded-xl border-2 border-dashed border-stone-300 bg-stone-50/40 space-y-3">
            <div className="flex items-center justify-between">
              <h4 className="text-xs font-bold uppercase tracking-wider text-stone-700 flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                Attending Physician Review & Sign-Off
              </h4>
              {recentAlert && <span className="text-[10px] text-stone-400 font-mono-data">Alert ID: {recentAlert.id}</span>}
            </div>
            <p className="text-xs text-stone-500">
              To be completed by the reviewing clinician after bedside assessment.
            </p>
            <div className="grid grid-cols-2 gap-6 pt-6 text-xs">
              <div>
                <div className="border-b border-stone-400 h-6" />
                <span className="text-[10px] text-stone-400 uppercase font-mono-data block pt-1">Clinician name &amp; signature</span>
              </div>
              <div>
                <div className="border-b border-stone-400 h-6" />
                <span className="text-[10px] text-stone-400 uppercase font-mono-data block pt-1">Date &amp; time</span>
              </div>
            </div>
          </div>

          {/* Document Footer Disclaimer */}
          <div className="text-[10px] text-stone-400 pt-4 border-t border-stone-200 flex items-center justify-between">
            <span>Generated by VitaGuard (research prototype, not a certified medical device). Not a medical record.</span>
            <span>Page 1 of 1</span>
          </div>
        </div>
      </div>
    </div>
  );
};
