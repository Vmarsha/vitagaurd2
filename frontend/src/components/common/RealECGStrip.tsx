import React, { useEffect, useRef } from 'react';
import { formatLocal } from '../../services/time';

interface RealECGStripProps {
  /** Raw AD8232 samples (ESP32 ADC, 0-4095), oldest first */
  samples: number[];
  sampleRate: number;
  leadsOff: boolean | null;
  streaming: boolean;
  receivedAt: string | null;
  height?: number;
}

/**
 * Draws the ECG samples actually received from the ESP32 (AD8232).
 * Nothing is synthesised: if no samples arrive, the strip says so.
 */
export const RealECGStrip: React.FC<RealECGStripProps> = ({
  samples, sampleRate, leadsOff, streaming, receivedAt, height = 190,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const hasData = samples.length > 10 && !leadsOff;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.parentElement?.clientWidth || 600;
    canvas.width = w * dpr;
    canvas.height = height * dpr;
    canvas.style.width = `${w}px`;
    canvas.style.height = `${height}px`;
    ctx.scale(dpr, dpr);

    // ECG paper grid: 1 s = 5 large squares (25 mm/s convention)
    ctx.fillStyle = '#252823';
    ctx.fillRect(0, 0, w, height);
    const secondsShown = Math.max(1, samples.length / sampleRate);
    const pxPerSecond = w / Math.max(secondsShown, 4);
    const large = pxPerSecond / 5;
    ctx.lineWidth = 0.5;
    for (let gx = 0, i = 0; gx < w; gx += large / 5, i++) {
      ctx.strokeStyle = i % 5 === 0 ? 'rgba(107,112,92,0.45)' : 'rgba(107,112,92,0.15)';
      ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, height); ctx.stroke();
    }
    for (let gy = 0, i = 0; gy < height; gy += large / 5, i++) {
      ctx.strokeStyle = i % 5 === 0 ? 'rgba(107,112,92,0.45)' : 'rgba(107,112,92,0.15)';
      ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(w, gy); ctx.stroke();
    }

    if (!hasData) return;

    // Auto-scale to the signal (robust to outliers: 1st-99th percentile)
    const sorted = [...samples].sort((a, b) => a - b);
    const lo = sorted[Math.floor(sorted.length * 0.01)];
    const hi = sorted[Math.ceil(sorted.length * 0.99) - 1];
    const span = Math.max(hi - lo, 50);
    const pad = height * 0.12;
    const y = (v: number) => height - pad - ((v - lo) / span) * (height - 2 * pad);

    ctx.strokeStyle = '#7ee787';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    samples.forEach((v, i) => {
      const x = (i / sampleRate) * pxPerSecond;
      if (i === 0) ctx.moveTo(x, y(v)); else ctx.lineTo(x, y(v));
    });
    ctx.stroke();
  }, [samples, sampleRate, height, hasData]);

  let message: string | null = null;
  if (leadsOff) message = 'ECG leads off — attach the AD8232 electrodes (RA, LA, RL).';
  else if (!streaming && samples.length === 0)
    message = 'No ECG samples received from the device. Update the ESP32 firmware to v2.1 to stream ECG.';

  return (
    <div className="relative rounded-xl overflow-hidden border border-stone-700">
      <canvas ref={canvasRef} />
      <div className="absolute top-2 left-3 flex items-center gap-2 text-[11px] font-mono-data text-stone-300">
        <span className="px-2 py-0.5 rounded bg-black/40 border border-stone-600">AD8232 · single lead</span>
        <span className="px-2 py-0.5 rounded bg-black/40 border border-stone-600">{sampleRate} Hz</span>
        {hasData && (
          <span className="px-2 py-0.5 rounded bg-black/40 border border-stone-600">
            last {(samples.length / sampleRate).toFixed(1)} s · auto-scaled
          </span>
        )}
      </div>
      {receivedAt && (
        <div className="absolute top-2 right-3 text-[10px] font-mono-data text-stone-400">
          received {formatLocal(receivedAt)}
        </div>
      )}
      {message && (
        <div className="absolute inset-0 flex items-center justify-center p-6">
          <p className="text-xs text-stone-200 bg-black/50 border border-stone-600 rounded-lg px-4 py-2 text-center max-w-md">
            {message}
          </p>
        </div>
      )}
      <div className="px-3 py-1.5 bg-[#1c1e1a] text-[10px] text-stone-400 border-t border-stone-700">
        Raw signal for monitoring only — not a diagnostic 12-lead ECG. Rhythm is not interpreted.
      </div>
    </div>
  );
};
