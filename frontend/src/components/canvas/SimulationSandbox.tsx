import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  ClipboardPlus,
  FlaskConical,
  Maximize2,
  Minimize2,
  Play,
  RefreshCw,
  Sliders,
  Target,
} from "lucide-react";
import type { InteractiveSimulationData } from "../../types";
import { useI18n } from "../../i18n";

export interface SimulationParamSyncRequest {
  seq: number;
  simulationId?: string;
  values: Record<string, unknown>;
}

interface SimulationSandboxProps {
  simulation: InteractiveSimulationData | null;
  isLoading: boolean;
  compact?: boolean;
  latestValues?: Record<string, unknown>;
  paramSyncRequest?: SimulationParamSyncRequest | null;
  onGenerateSimulation: () => void;
  onSimulationChange: (widgetId: string, values: Record<string, unknown>) => void;
  onRecordObservation?: (simTitle: string, values: Record<string, unknown>) => void;
}

export const SimulationSandbox: React.FC<SimulationSandboxProps> = ({
  simulation,
  isLoading,
  compact = false,
  latestValues,
  paramSyncRequest,
  onGenerateSimulation,
  onSimulationChange,
  onRecordObservation,
}) => {
  const { tx } = useI18n();
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const demoTimerRef = useRef<number | null>(null);
  const [isDemoPlaying, setIsDemoPlaying] = useState(false);
  const [isExpanded, setIsExpanded] = useState(false);
  const [recordedOnce, setRecordedOnce] = useState(false);

  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      const data = event.data;
      if (data && typeof data === "object" && data.type === "OMNI_SIMULATION_CHANGE") {
        const widgetId = String(data.widget_id || simulation?.simulation_id || "simulation_lab");
        const values =
          data.values && typeof data.values === "object"
            ? (data.values as Record<string, unknown>)
            : {};
        onSimulationChange(widgetId, values);
      }
    };

    window.addEventListener("message", handleMessage);
    return () => window.removeEventListener("message", handleMessage);
  }, [simulation?.simulation_id, onSimulationChange]);

  useEffect(() => {
    if (!paramSyncRequest || paramSyncRequest.seq <= 0 || !simulation) return;
    if (
      paramSyncRequest.simulationId &&
      simulation.simulation_id &&
      paramSyncRequest.simulationId !== simulation.simulation_id
    ) {
      return;
    }
    iframeRef.current?.contentWindow?.postMessage(
      { type: "OMNI_SET_PARAMS", values: paramSyncRequest.values },
      "*"
    );
  }, [paramSyncRequest, simulation]);

  useEffect(() => {
    return () => {
      if (demoTimerRef.current !== null) {
        window.clearInterval(demoTimerRef.current);
      }
    };
  }, []);

  const targetMeta = useMemo(() => {
    if (!simulation) return null;
    const firstParam = simulation.parameters?.[0];
    const pName = simulation.target_param || firstParam?.name || "";
    const pTarget =
      typeof simulation.target_value === "number"
        ? simulation.target_value
        : simulation.teacher_preset && pName && typeof simulation.teacher_preset[pName] === "number"
          ? simulation.teacher_preset[pName]
          : firstParam
            ? Number((firstParam.min_val + 0.65 * (firstParam.max_val - firstParam.min_val)).toFixed(2))
            : null;
    const tol = Math.max(0.05, Number(simulation.target_tolerance ?? 0.2));
    const preset: Record<string, number> = {
      ...(simulation.teacher_preset || {}),
    };
    if (Object.keys(preset).length === 0 && pName && pTarget !== null) {
      preset[pName] = pTarget;
    }
    return {
      paramName: pName,
      targetValue: pTarget,
      tolerance: tol,
      preset,
      prompt:
        simulation.challenge_prompt ||
        (pName && pTarget !== null
          ? tx(
              `Thử kéo ${pName} tới ~${pTarget} để kiểm chứng trạng thái ổn định.`,
              `Drag ${pName} to ~${pTarget} to verify the target state.`
            )
          : ""),
    };
  }, [simulation, tx]);

  const currentTargetVal =
    targetMeta?.paramName && latestValues && latestValues[targetMeta.paramName] !== undefined
      ? Number(latestValues[targetMeta.paramName])
      : null;

  const isMissionCompleted = Boolean(
    targetMeta &&
      targetMeta.targetValue !== null &&
      currentTargetVal !== null &&
      !Number.isNaN(currentTargetVal) &&
      Math.abs(currentTargetVal - targetMeta.targetValue) <= targetMeta.tolerance
  );

  const handleTeacherDemo = () => {
    if (!simulation || !targetMeta || Object.keys(targetMeta.preset).length === 0) return;
    if (demoTimerRef.current !== null) {
      window.clearInterval(demoTimerRef.current);
      demoTimerRef.current = null;
    }

    const startVals: Record<string, number> = {};
    for (const key of Object.keys(targetMeta.preset)) {
      const liveNum = latestValues?.[key] !== undefined ? Number(latestValues[key]) : NaN;
      const paramDef = simulation.parameters?.find((p) => p.name === key);
      startVals[key] = !Number.isNaN(liveNum) ? liveNum : (paramDef?.default_val ?? 0);
    }

    const totalFrames = 14;
    let frame = 0;
    setIsDemoPlaying(true);

    demoTimerRef.current = window.setInterval(() => {
      frame += 1;
      const ratio = Math.min(1, frame / totalFrames);
      const interpolated: Record<string, number> = {};
      for (const [key, endVal] of Object.entries(targetMeta.preset)) {
        const s = startVals[key] ?? 0;
        const val = s + (endVal - s) * ratio;
        const paramDef = simulation.parameters?.find((p) => p.name === key);
        const decimals = paramDef && paramDef.step >= 1 ? 0 : 2;
        interpolated[key] = Number(val.toFixed(decimals));
      }
      iframeRef.current?.contentWindow?.postMessage(
        { type: "OMNI_SET_PARAMS", values: interpolated },
        "*"
      );
      if (ratio >= 1) {
        if (demoTimerRef.current !== null) {
          window.clearInterval(demoTimerRef.current);
          demoTimerRef.current = null;
        }
        setIsDemoPlaying(false);
      }
    }, 55);
  };

  if (!simulation) {
    return (
      <div
        data-testid="simulation-empty"
        className="p-8 rounded-2xl bg-white border border-dashed border-[#CBD5E1] text-center space-y-4"
      >
        <div>
          <div className="inline-flex items-center justify-center gap-2">
            <FlaskConical className="w-5 h-5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
            <h4 className="text-base font-bold text-[#0B0D12] tracking-[-0.015em]">
              {tx("Phòng Thí Nghiệm Tương Tác", "Interactive Simulation Lab")}
            </h4>
          </div>
          <p className="text-xs text-[#4B5565] max-w-md mx-auto mt-1.5 leading-relaxed">
            {tx(
              "Biến công thức thành đồ thị sống để kéo thử và nhìn tận mắt sự biến thiên.",
              "Turn formulas into live interactive graphs so you can drag parameters and inspect behavior."
            )}
          </p>
        </div>
        <button
          type="button"
          data-testid="simulation-generate-btn"
          disabled={isLoading}
          onClick={onGenerateSimulation}
          className="px-4 py-2 rounded-xl bg-[#1D4ED8] hover:bg-[#1E40AF] text-xs font-semibold text-white disabled:opacity-40 inline-flex items-center gap-2 transition-colors"
        >
          <FlaskConical className="w-3.5 h-3.5" strokeWidth={1.75} />
          <span>
            {isLoading
              ? tx("Đang dựng mô phỏng...", "Building simulation...")
              : tx("Dựng mô phỏng lên bảng", "Build Simulation on Board")}
          </span>
        </button>
      </div>
    );
  }

  return (
    <div
      data-testid="simulation-sandbox"
      className={
        isExpanded
          ? "fixed inset-4 z-50 rounded-2xl bg-white border border-[#CBD5E1] shadow-popover p-4 flex flex-col gap-3"
          : compact
            ? "space-y-2.5"
            : "space-y-3"
      }
    >
      <div className="flex flex-wrap items-center justify-between gap-2 pb-1">
        <div className="min-w-0">
          <h4 className="text-xs font-bold text-[#0B0D12] flex items-center gap-1.5 truncate">
            <Sliders className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
            <span className="truncate">{simulation.title}</span>
          </h4>
          {!compact && simulation.description && (
            <p className="text-xs text-[#4B5565] mt-0.5">{simulation.description}</p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {targetMeta && Object.keys(targetMeta.preset).length > 0 && (
            <button
              type="button"
              disabled={isDemoPlaying}
              onClick={handleTeacherDemo}
              className="px-2.5 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[11px] font-semibold text-[#1D4ED8] hover:text-white inline-flex items-center gap-1 disabled:opacity-50 transition-colors"
            >
              <Play className="w-3 h-3" strokeWidth={2} />
              <span>
                {isDemoPlaying
                  ? tx("Thầy đang kéo mẫu...", "Playing preset...")
                  : tx("Xem Thầy kéo mẫu", "Tutor Preset Demo")}
              </span>
            </button>
          )}
          <button
            type="button"
            disabled={isLoading}
            onClick={onGenerateSimulation}
            className="px-2 py-1 rounded-lg bg-[#F8FAFC] hover:bg-[#F1F5F9] border border-[#E2E7F0] text-[11px] font-medium text-[#4B5565] hover:text-[#0B0D12] inline-flex items-center gap-1 disabled:opacity-40 transition-colors"
            title={tx("Biên dịch lại mô phỏng", "Regenerate simulation")}
          >
            <RefreshCw className={`w-3 h-3 ${isLoading ? "animate-spin" : ""}`} strokeWidth={1.75} />
            {!compact && <span>{tx("Tạo lại", "Rebuild")}</span>}
          </button>
          <button
            type="button"
            onClick={() => setIsExpanded((v) => !v)}
            aria-label={
              isExpanded
                ? tx("Thu gọn mô phỏng", "Collapse simulation")
                : tx("Phóng rộng mô phỏng", "Expand simulation")
            }
            title={isExpanded ? tx("Thu gọn", "Collapse") : tx("Phóng rộng", "Expand")}
            className="p-1.5 rounded-lg bg-[#F8FAFC] hover:bg-[#EFF6FF] border border-[#E2E7F0] text-[#4B5565] hover:text-[#1D4ED8] transition-colors"
          >
            {isExpanded ? (
              <Minimize2 className="w-3.5 h-3.5" strokeWidth={1.75} />
            ) : (
              <Maximize2 className="w-3.5 h-3.5" strokeWidth={1.75} />
            )}
          </button>
        </div>
      </div>

      {targetMeta?.prompt && (
        <div
          className={`flex flex-wrap items-center justify-between gap-2 py-1.5 border-y text-[11px] transition-colors ${
            isMissionCompleted
              ? "border-[#BBF7D0] text-[#15803D]"
              : "border-[#E2E7F0] text-[#0B0D12]"
          }`}
        >
          <span className="inline-flex items-center gap-1.5 font-medium">
            {isMissionCompleted ? (
              <CheckCircle2 className="w-3.5 h-3.5 text-[#15803D] shrink-0" strokeWidth={2} />
            ) : (
              <Target className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
            )}
            <span>
              {isMissionCompleted
                ? tx(
                    `Chuẩn xác! (${targetMeta.paramName} = ${currentTargetVal})`,
                    `Verified! (${targetMeta.paramName} = ${currentTargetVal})`
                  )
                : targetMeta.prompt}
            </span>
          </span>
          {onRecordObservation && latestValues && Object.keys(latestValues).length > 0 && (
            <button
              type="button"
              onClick={() => {
                setRecordedOnce(true);
                onRecordObservation(simulation.title, latestValues);
              }}
              className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-lg font-semibold transition-colors ${
                isMissionCompleted
                  ? "bg-[#15803D] hover:bg-[#166534] text-white"
                  : "bg-white hover:bg-[#EFF6FF] border border-[#CBD5E1] text-[#1D4ED8]"
              }`}
            >
              <ClipboardPlus className="w-3 h-3" strokeWidth={1.75} />
              <span>
                {recordedOnce
                  ? tx("Ghi thêm dòng", "Log Another Row")
                  : tx("Ghi vào bảng", "Log to Board")}
              </span>
            </button>
          )}
        </div>
      )}

      <iframe
        ref={iframeRef}
        data-testid="simulation-iframe"
        sandbox="allow-scripts"
        srcDoc={simulation.html_code}
        title={simulation.title}
        onLoad={() => {
          if (latestValues && Object.keys(latestValues).length > 0) {
            iframeRef.current?.contentWindow?.postMessage(
              { type: "OMNI_SET_PARAMS", values: latestValues },
              "*"
            );
          }
        }}
        className={`w-full rounded-xl border border-[#E2E7F0] bg-[#F8FAFC] ${
          isExpanded ? "flex-1 min-h-[380px]" : compact ? "h-[272px]" : "h-[330px]"
        }`}
      />

      {latestValues && Object.keys(latestValues).length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono tabular-nums text-[#4B5565]">
          {Object.entries(latestValues).map(([k, v]) => (
            <span
              key={k}
              className="px-2 py-0.5 rounded-md bg-[#F8FAFC] border border-[#E2E7F0] text-[#0B0D12]"
            >
              {k} = <strong className="text-[#1D4ED8]">{String(v)}</strong>
            </span>
          ))}
        </div>
      )}
    </div>
  );
};
