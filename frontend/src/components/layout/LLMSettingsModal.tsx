import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cpu,
  Info,
  KeyRound,
  Plus,
  Power,
  RefreshCw,
  Sliders,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import {
  addProviderKeys,
  deleteProviderKey,
  fetchLLMSettings,
  patchProviderKey,
  testLLMConnection,
  updateLLMSettings,
} from "../../services/api";
import type { LLMKeyItem, LLMProviderMeta, LLMSettingsState, LLMTestResult } from "../../types";
import { useI18n } from "../../i18n";

interface LLMSettingsModalProps {
  isOpen: boolean;
  refreshSeq?: number;
  onClose: () => void;
  onConfigChanged?: (state: LLMSettingsState) => void;
}

const PRIMARY_PROVIDERS = ["gemini", "openai", "claude", "deepseek"];

export const LLMSettingsModal: React.FC<LLMSettingsModalProps> = ({
  isOpen,
  refreshSeq = 0,
  onClose,
  onConfigChanged,
}) => {
  const { tx } = useI18n();
  const [state, setState] = useState<LLMSettingsState | null>(null);
  const [selectedTab, setSelectedTab] = useState<string>("gemini");
  const [customModelDraft, setCustomModelDraft] = useState<string>("");
  const [keysInput, setKeysInput] = useState<string>("");
  const [keyLabelInput, setKeyLabelInput] = useState<string>("");
  const [showAdvanced, setShowAdvanced] = useState<boolean>(false);
  const [showExtraProviders, setShowExtraProviders] = useState<boolean>(false);
  const [rpmDraft, setRpmDraft] = useState<string>("");
  const [workersDraft, setWorkersDraft] = useState<string>("");
  const [busy, setBusy] = useState<boolean>(false);
  const [testingId, setTestingId] = useState<string>("");
  const [banner, setBanner] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  const onConfigChangedRef = useRef(onConfigChanged);
  const selectedTabRef = useRef(selectedTab);

  useEffect(() => {
    onConfigChangedRef.current = onConfigChanged;
    selectedTabRef.current = selectedTab;
  }, [onConfigChanged, selectedTab]);

  const applyServerState = useCallback(
    (next: LLMSettingsState, opts: { syncTab?: boolean; notifyParent?: boolean } = {}) => {
      const { syncTab = false, notifyParent = true } = opts;
      setState(next);
      const targetTab = syncTab ? next.active_provider || "gemini" : selectedTabRef.current;
      if (syncTab) {
        setSelectedTab(targetTab);
        if (!PRIMARY_PROVIDERS.includes(next.active_provider)) {
          setShowExtraProviders(true);
        }
      }
      setCustomModelDraft(next.active_model || "");
      const activeProvMeta = next.providers.find((p) => p.id === targetTab);
      if (activeProvMeta) {
        setRpmDraft(
          activeProvMeta.custom_per_key_rpm !== null && activeProvMeta.custom_per_key_rpm !== undefined
            ? String(activeProvMeta.custom_per_key_rpm)
            : String(activeProvMeta.effective_per_key_rpm)
        );
      }
      setWorkersDraft(next.max_parallel_workers ? String(next.max_parallel_workers) : "");
      if (notifyParent) {
        onConfigChangedRef.current?.(next);
      }
    },
    []
  );

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    fetchLLMSettings()
      .then((res) => {
        if (!cancelled) {
          setBanner(null);
          applyServerState(res, { syncTab: true, notifyParent: false });
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setBanner({
            tone: "err",
            text: err instanceof Error ? err.message : "Failed to load AI settings.",
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, refreshSeq, applyServerState]);

  const visibleProviders = useMemo<LLMProviderMeta[]>(() => {
    if (!state) return [];
    if (showExtraProviders) return state.providers;
    return state.providers.filter((p) => PRIMARY_PROVIDERS.includes(p.id));
  }, [state, showExtraProviders]);

  const currentProviderMeta = useMemo<LLMProviderMeta | undefined>(
    () => state?.providers.find((p) => p.id === selectedTab),
    [state, selectedTab]
  );

  const currentKeys = useMemo<LLMKeyItem[]>(
    () => (state?.keys?.[selectedTab] ? state.keys[selectedTab] : []),
    [state, selectedTab]
  );

  if (!isOpen) return null;

  const handleSelectProviderAndActivate = async (provId: string) => {
    setSelectedTab(provId);
    setBanner(null);
    if (!state) return;
    const meta = state.providers.find((p) => p.id === provId);
    if (meta) {
      setRpmDraft(
        meta.custom_per_key_rpm !== null && meta.custom_per_key_rpm !== undefined
          ? String(meta.custom_per_key_rpm)
          : String(meta.effective_per_key_rpm)
      );
    }
    if (state.active_provider === provId) return;
    setBusy(true);
    try {
      const nextModel = meta?.default_model || "";
      const updated = await updateLLMSettings({
        active_provider: provId,
        active_model: nextModel,
      });
      applyServerState(updated);
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : tx("Không thể đổi nhà cung cấp.", "Could not switch provider."),
      });
    } finally {
      setBusy(false);
    }
  };

  const handlePickModel = async (modelId: string) => {
    const clean = modelId.trim();
    if (!clean || !state) return;
    setCustomModelDraft(clean);
    setBusy(true);
    setBanner(null);
    try {
      const updated = await updateLLMSettings({
        active_provider: selectedTab,
        active_model: clean,
      });
      applyServerState(updated);
      setBanner({
        tone: "ok",
        text: tx(`Đã chuyển sang ${clean}`, `Switched active model to ${clean}`),
      });
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : tx("Lỗi lưu model.", "Failed to update model."),
      });
    } finally {
      setBusy(false);
    }
  };

  const handleAddKeysSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!keysInput.trim() || busy) return;
    setBusy(true);
    setBanner(null);
    try {
      const res = await addProviderKeys({
        provider: selectedTab,
        api_keys: keysInput,
        label: keyLabelInput.trim(),
      });
      setKeysInput("");
      setKeyLabelInput("");
      applyServerState(res.state);
      setBanner({
        tone: "ok",
        text: tx(
          `Đã thêm ${res.added_count} API Key vào hồ xoay vòng ${currentProviderMeta?.label || selectedTab}.`,
          `Added ${res.added_count} API key(s) to the ${currentProviderMeta?.label || selectedTab} rotation pool.`
        ),
      });
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : tx("Thêm API Key thất bại.", "Failed to add API keys."),
      });
    } finally {
      setBusy(false);
    }
  };

  const handleToggleKey = async (item: LLMKeyItem) => {
    setBusy(true);
    setBanner(null);
    try {
      const res = await patchProviderKey(item.provider, item.key_id, { enabled: !item.enabled });
      applyServerState(res.state);
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : tx("Không thể cập nhật key.", "Failed to toggle key."),
      });
    } finally {
      setBusy(false);
    }
  };

  const handleResetKey = async (item: LLMKeyItem) => {
    setBusy(true);
    setBanner(null);
    try {
      const res = await patchProviderKey(item.provider, item.key_id, { enabled: true, reset_health: true });
      applyServerState(res.state);
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : tx("Không thể đặt lại trạng thái key.", "Failed to reset key."),
      });
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteKey = async (item: LLMKeyItem) => {
    setBusy(true);
    setBanner(null);
    try {
      const res = await deleteProviderKey(item.provider, item.key_id);
      applyServerState(res.state);
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : tx("Không thể xóa key.", "Failed to delete key."),
      });
    } finally {
      setBusy(false);
    }
  };

  const renderTestFeedback = (res: LLMTestResult) => {
    if (res.state) {
      applyServerState(res.state);
    }
    if (res.ok) {
      setBanner({
        tone: "ok",
        text: tx(
          `Kết nối thành công (${res.model}${res.masked_key ? ` · ${res.masked_key}` : ""}) — ${res.latency_ms ?? 0}ms`,
          `Connection verified (${res.model}${res.masked_key ? ` · ${res.masked_key}` : ""}) — ${res.latency_ms ?? 0}ms`
        ),
      });
    } else {
      setBanner({
        tone: "err",
        text: tx(`Lỗi kết nối: ${res.error || "Không xác định"}`, `Connection failed: ${res.error || "Unknown error"}`),
      });
    }
  };

  const handleTestPool = async () => {
    setTestingId("pool");
    setBanner(null);
    try {
      const modelToTest =
        selectedTab === state?.active_provider
          ? customModelDraft.trim() || state?.active_model
          : currentProviderMeta?.default_model;
      const res = await testLLMConnection({ provider: selectedTab, model: modelToTest });
      renderTestFeedback(res);
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : tx("Kiểm tra kết nối thất bại.", "Connection check failed."),
      });
    } finally {
      setTestingId("");
    }
  };

  const handleTestSingleKey = async (item: LLMKeyItem) => {
    setTestingId(item.key_id);
    setBanner(null);
    try {
      const modelToTest =
        selectedTab === state?.active_provider
          ? customModelDraft.trim() || state?.active_model
          : currentProviderMeta?.default_model;
      const res = await testLLMConnection({
        provider: item.provider,
        model: modelToTest,
        key_id: item.key_id,
      });
      renderTestFeedback(res);
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : tx("Kiểm tra key thất bại.", "Key check failed."),
      });
    } finally {
      setTestingId("");
    }
  };

  const handleSaveThroughput = async () => {
    if (!state) return;
    setBusy(true);
    setBanner(null);
    try {
      const parsedRpm = rpmDraft.trim() === "" ? null : Math.max(0, Number.parseInt(rpmDraft, 10) || 0);
      const parsedWorkers =
        workersDraft.trim() === "" ? null : Math.max(1, Math.min(16, Number.parseInt(workersDraft, 10) || 1));
      const updated = await updateLLMSettings({
        per_key_rpm_provider: selectedTab,
        per_key_rpm: parsedRpm,
        max_parallel_workers: parsedWorkers,
      });
      applyServerState(updated);
      setBanner({
        tone: "ok",
        text: tx("Đã cập nhật giới hạn RPM & luồng song song.", "Updated per-key RPM and parallel workers."),
      });
    } catch (err: unknown) {
      setBanner({
        tone: "err",
        text: err instanceof Error ? err.message : tx("Lưu cấu hình thất bại.", "Failed to save settings."),
      });
    } finally {
      setBusy(false);
    }
  };

  const getStatusBadge = (item: LLMKeyItem) => {
    if (!item.enabled || item.status === "disabled") {
      return {
        cls: "bg-[#F1F5F9] text-[#4B5565] border-[#CBD5E1]",
        label: tx("Đang tắt", "Disabled"),
      };
    }
    if (item.status === "cooldown") {
      return {
        cls: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
        label: tx(`Đang hồi ${item.cooldown_remaining_s}s`, `Cooldown ${item.cooldown_remaining_s}s`),
      };
    }
    if (item.status === "daily_exhausted") {
      return {
        cls: "bg-[#FFF1F2] text-[#BE123C] border-[#FECDD3]",
        label: tx("Hết quota ngày", "Quota Exhausted"),
      };
    }
    if (item.status === "invalid") {
      return {
        cls: "bg-[#FFF1F2] text-[#BE123C] border-[#FECDD3]",
        label: tx("Key lỗi (401)", "Invalid Key"),
      };
    }
    return {
      cls: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]",
      label: tx("Sẵn sàng", "Healthy"),
    };
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#0B0D12]/45 backdrop-blur-sm p-4">
      <div
        role="dialog"
        aria-label={tx("Quản lý AI Model & Xoay vòng API Key", "AI Models & API Key Rotation Pool")}
        className="w-full max-w-2xl max-h-[90dvh] flex flex-col rounded-2xl bg-white border border-[#CBD5E1] shadow-popover overflow-hidden"
      >
        {/* Header */}
        <div className="px-5 py-4 border-b border-[#E2E7F0] flex items-center justify-between gap-3 bg-white shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-xl bg-[#0B0D12] text-white flex items-center justify-center shrink-0">
              <KeyRound className="w-4 h-4" strokeWidth={1.75} />
            </div>
            <div className="min-w-0">
              <h3 className="text-sm font-bold text-[#0B0D12] tracking-[-0.015em] truncate">
                {tx("AI Models & Bộ Xoay Vòng API Key (2026)", "AI Models & Multi-Key Rotation Pool (2026)")}
              </h3>
              <p className="text-[11px] text-[#4B5565] truncate">
                {tx(
                  "Tự động chia tải song song, chuyển key tức thì khi chạm giới hạn 429 và gửi lát cắt PDF PyMuPDF",
                  "Parallel load balancing, 0ms 429 failover, and direct PyMuPDF PDF slice dispatch"
                )}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label={tx("Đóng cấu hình AI", "Close AI settings")}
            className="p-1.5 rounded-lg text-[#697586] hover:text-[#0B0D12] hover:bg-[#F5F7FA] transition-colors"
          >
            <X className="w-4 h-4" strokeWidth={1.75} />
          </button>
        </div>

        {/* Body */}
        <div className="p-5 overflow-y-auto space-y-5">
          {/* Provider Tabs */}
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold text-[#0B0D12]">
                {tx("1. Chọn Nhà cung cấp AI", "1. Select AI Provider")}
              </span>
              <button
                type="button"
                onClick={() => setShowExtraProviders((v) => !v)}
                className="text-[11px] font-medium text-[#4B5565] hover:text-[#1D4ED8]"
              >
                {showExtraProviders
                  ? tx("Ẩn Groq / Ollama", "Hide Groq / Ollama")
                  : tx("+ Hiện thêm Groq / Ollama", "+ Show Groq / Ollama")}
              </button>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              {visibleProviders.map((prov) => {
                const isSelected = selectedTab === prov.id;
                const isActiveEngine = state?.active_provider === prov.id;
                return (
                  <button
                    key={prov.id}
                    type="button"
                    disabled={busy}
                    onClick={() => handleSelectProviderAndActivate(prov.id)}
                    className={`p-2.5 rounded-xl border text-left transition-colors ${
                      isSelected
                        ? "bg-[#0B0D12] border-[#0B0D12] text-white"
                        : "bg-[#F8FAFC] hover:bg-white border-[#E2E7F0] hover:border-[#93C5FD] text-[#0B0D12]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-xs font-bold truncate">{prov.label}</span>
                      {isActiveEngine && (
                        <span
                          className={`w-2 h-2 rounded-full shrink-0 ${
                            isSelected ? "bg-[#60A5FA]" : "bg-[#1D4ED8]"
                          }`}
                        />
                      )}
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[11px] font-mono tabular-nums opacity-85">
                      <span>
                        {prov.requires_key
                          ? `${prov.usable_keys}/${prov.total_keys} keys`
                          : tx("Local", "Local")}
                      </span>
                      <span>{prov.supports_pdf_vision ? "PDF+Img" : prov.supports_vision ? "Vision" : "Text"}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Model Selector */}
          {currentProviderMeta && (
            <div className="p-3.5 rounded-xl bg-[#F8FAFC] border border-[#E2E7F0] space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <Cpu className="w-3.5 h-3.5 text-[#1D4ED8]" strokeWidth={1.75} />
                  <span className="text-xs font-bold text-[#0B0D12]">
                    {tx("2. Chọn Model thế hệ mới (2026)", "2. Select Active Model (2026)")}
                  </span>
                </div>
                <button
                  type="button"
                  disabled={testingId === "pool" || busy}
                  onClick={handleTestPool}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white hover:bg-[#EFF6FF] border border-[#CBD5E1] hover:border-[#93C5FD] text-[11px] font-semibold text-[#1D4ED8] transition-colors disabled:opacity-45"
                >
                  <Zap className="w-3 h-3" strokeWidth={1.75} />
                  <span>
                    {testingId === "pool"
                      ? tx("Đang thử...", "Testing...")
                      : tx("Test kết nối Pool", "Test Pool Connection")}
                  </span>
                </button>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {currentProviderMeta.models.map((mod) => {
                  const activeMod = state?.active_provider === selectedTab && state?.active_model === mod;
                  return (
                    <button
                      key={mod}
                      type="button"
                      disabled={busy}
                      onClick={() => handlePickModel(mod)}
                      className={`px-2.5 py-1 rounded-lg text-xs font-mono transition-colors border ${
                        activeMod
                          ? "bg-[#1D4ED8] border-[#1D4ED8] text-white font-semibold"
                          : "bg-white hover:bg-[#EFF6FF] border-[#E2E7F0] text-[#0B0D12]"
                      }`}
                    >
                      {mod}
                    </button>
                  );
                })}
              </div>

              <div className="flex items-center gap-2">
                <input
                  type="text"
                  value={customModelDraft}
                  onChange={(e) => setCustomModelDraft(e.target.value)}
                  placeholder={tx("Hoặc nhập mã model tùy chỉnh...", "Or enter any custom model ID...")}
                  className="flex-1 px-3 py-1.5 rounded-lg bg-white border border-[#CBD5E1] text-xs font-mono text-[#0B0D12] placeholder-[#697586] focus:outline-none focus:border-[#2563EB]"
                />
                <button
                  type="button"
                  disabled={!customModelDraft.trim() || busy}
                  onClick={() => handlePickModel(customModelDraft)}
                  className="px-3 py-1.5 rounded-lg bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-xs font-semibold whitespace-nowrap disabled:opacity-40 transition-colors"
                >
                  {tx("Áp dụng Model", "Apply Model")}
                </button>
              </div>
            </div>
          )}

          {/* Banner */}
          {banner && (
            <div
              className={`p-3 rounded-xl border text-xs flex items-center gap-2 font-medium ${
                banner.tone === "ok"
                  ? "bg-[#F0FDF4] border-[#BBF7D0] text-[#15803D]"
                  : "bg-[#FFF1F2] border-[#FECDD3] text-[#BE123C]"
              }`}
            >
              {banner.tone === "ok" ? (
                <CheckCircle2 className="w-4 h-4 shrink-0" strokeWidth={1.75} />
              ) : (
                <AlertCircle className="w-4 h-4 shrink-0" strokeWidth={1.75} />
              )}
              <span className="break-all">{banner.text}</span>
            </div>
          )}

          {/* Multi-Key Pool Manager */}
          {currentProviderMeta?.requires_key && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-bold text-[#0B0D12]">
                  {tx(
                    `3. Hồ chứa & Xoay vòng API Key — ${currentProviderMeta.label}`,
                    `3. API Key Rotation Pool — ${currentProviderMeta.label}`
                  )}
                </span>
                <span className="text-[11px] font-mono tabular-nums text-[#4B5565]">
                  {tx(
                    `Sẵn sàng: ${currentProviderMeta.usable_keys}/${currentProviderMeta.total_keys} key · Luồng song song: ${state?.effective_parallel_workers ?? 1}x`,
                    `Ready: ${currentProviderMeta.usable_keys}/${currentProviderMeta.total_keys} keys · Parallel workers: ${state?.effective_parallel_workers ?? 1}x`
                  )}
                </span>
              </div>

              <form onSubmit={handleAddKeysSubmit} className="p-3.5 rounded-xl bg-[#F8FAFC] border border-[#E2E7F0] space-y-2.5">
                <textarea
                  rows={2}
                  value={keysInput}
                  onChange={(e) => setKeysInput(e.target.value)}
                  placeholder={tx(
                    "Dán 1 hoặc nhiều API Key cùng lúc (mỗi dòng 1 key hoặc cách nhau dấu phẩy)...",
                    "Paste one or multiple API keys at once (one per line or comma-separated)..."
                  )}
                  className="w-full px-3 py-2 rounded-lg bg-white border border-[#CBD5E1] text-xs font-mono text-[#0B0D12] placeholder-[#697586] focus:outline-none focus:border-[#2563EB]"
                />
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <input
                    type="text"
                    value={keyLabelInput}
                    onChange={(e) => setKeyLabelInput(e.target.value)}
                    placeholder={tx("Ghi chú (tùy chọn, VD: Project B)...", "Optional label (e.g., Project B)...")}
                    className="flex-1 min-w-[180px] px-2.5 py-1.5 rounded-lg bg-white border border-[#CBD5E1] text-xs text-[#0B0D12] placeholder-[#697586] focus:outline-none focus:border-[#2563EB]"
                  />
                  <button
                    type="submit"
                    disabled={!keysInput.trim() || busy}
                    className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-[#1D4ED8] hover:bg-[#1E40AF] text-white text-xs font-semibold disabled:opacity-40 transition-colors"
                  >
                    <Plus className="w-3.5 h-3.5" strokeWidth={2} />
                    <span>{tx("Thêm vào vòng xoay", "Add to Rotation Pool")}</span>
                  </button>
                </div>
              </form>

              {selectedTab === "gemini" && (
                <div className="px-3 py-2 rounded-xl bg-[#EFF6FF] border border-[#BFDBFE] text-[11px] text-[#1E3A8A] flex items-start gap-2">
                  <Info className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0 mt-0.5" strokeWidth={1.75} />
                  <span>
                    {tx(
                      "Mẹo tăng tốc Gemini Free Tier: Hạn mức RPM được Google tính theo từng Google Cloud Project. Tạo API Key từ nhiều Project khác nhau sẽ nhân trực tiếp tổng băng thông nạp PDF song song.",
                      "Gemini Free Tier tip: Google enforces RPM limits per Cloud Project. Adding keys from separate Projects multiplies parallel PDF ingestion throughput."
                    )}
                  </span>
                </div>
              )}

              {/* Keys List */}
              {currentKeys.length === 0 ? (
                <div className="p-4 rounded-xl border border-dashed border-[#CBD5E1] text-center text-xs text-[#697586]">
                  {tx(
                    `Chưa có API Key nào cho ${currentProviderMeta.label}. Hãy dán key ở ô phía trên.`,
                    `No API keys configured for ${currentProviderMeta.label} yet. Paste your key(s) above.`
                  )}
                </div>
              ) : (
                <div className="divide-y divide-[#E2E7F0] rounded-xl border border-[#E2E7F0] bg-white overflow-hidden">
                  {currentKeys.map((item) => {
                    const badge = getStatusBadge(item);
                    return (
                      <div
                        key={item.key_id}
                        className="px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 hover:bg-[#F8FAFC]"
                      >
                        <div className="min-w-0 space-y-0.5">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-xs font-mono font-semibold text-[#0B0D12]">
                              {item.masked_key}
                            </span>
                            {item.label && (
                              <span className="px-1.5 py-0.5 rounded bg-[#F1F5F9] text-[11px] text-[#334155]">
                                {item.label}
                              </span>
                            )}
                            <span className={`px-2 py-0.5 rounded-full border text-[10px] font-semibold tabular-nums ${badge.cls}`}>
                              {badge.label}
                            </span>
                          </div>
                          <div className="text-[11px] font-mono tabular-nums text-[#697586]">
                            {tx("60s gần nhất:", "60s reqs:")} {item.recent_requests_60s}
                            {item.max_rpm > 0 ? `/${item.max_rpm}` : ""} · {tx("Đang chạy:", "In-flight:")} {item.in_flight} ·{" "}
                            {tx("Tổng gọi:", "Calls:")} {item.total_calls}
                          </div>
                        </div>

                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            type="button"
                            disabled={testingId === item.key_id || busy}
                            onClick={() => handleTestSingleKey(item)}
                            title={tx("Kiểm tra riêng key này", "Test this key")}
                            className="px-2 py-1 rounded-lg border border-[#E2E7F0] bg-white hover:bg-[#EFF6FF] text-[11px] font-medium text-[#1D4ED8] disabled:opacity-40"
                          >
                            {testingId === item.key_id ? "..." : tx("Test", "Test")}
                          </button>
                          {(item.status === "cooldown" || item.status === "daily_exhausted" || item.status === "invalid") && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleResetKey(item)}
                              title={tx("Đặt lại trạng thái lỗi/cooldown", "Reset error/cooldown state")}
                              className="p-1.5 rounded-lg border border-[#E2E7F0] bg-white hover:bg-[#F8FAFC] text-[#4B5565] hover:text-[#0B0D12]"
                            >
                              <RefreshCw className="w-3.5 h-3.5" strokeWidth={1.75} />
                            </button>
                          )}
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleToggleKey(item)}
                            title={item.enabled ? tx("Tạm tắt key này", "Disable key") : tx("Bật lại key này", "Enable key")}
                            className={`p-1.5 rounded-lg border transition-colors ${
                              item.enabled
                                ? "border-[#BFDBFE] bg-[#EFF6FF] text-[#1D4ED8]"
                                : "border-[#E2E7F0] bg-white text-[#697586]"
                            }`}
                          >
                            <Power className="w-3.5 h-3.5" strokeWidth={1.75} />
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleDeleteKey(item)}
                            title={tx("Xóa key khỏi hồ xoay vòng", "Remove key from pool")}
                            className="p-1.5 rounded-lg border border-[#E2E7F0] bg-white hover:bg-[#FFF1F2] text-[#697586] hover:text-[#BE123C]"
                          >
                            <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* Advanced Controls */}
          <div className="rounded-xl border border-[#E2E7F0] overflow-hidden">
            <button
              type="button"
              onClick={() => setShowAdvanced((v) => !v)}
              className="w-full px-4 py-2.5 bg-[#F8FAFC] hover:bg-[#F1F5F9] flex items-center justify-between text-xs font-semibold text-[#0B0D12] transition-colors"
            >
              <span className="inline-flex items-center gap-1.5">
                <Sliders className="w-3.5 h-3.5 text-[#1D4ED8]" strokeWidth={1.75} />
                <span>
                  {tx(
                    "Tùy chỉnh nâng cao (Tách vai trò Model, Tự mượn PDF Vision & Đa luồng)",
                    "Advanced Controls (Role Split, Auto PDF/Vision Borrowing & Parallel Workers)"
                  )}
                </span>
              </span>
              {showAdvanced ? (
                <ChevronUp className="w-4 h-4 text-[#4B5565]" strokeWidth={1.75} />
              ) : (
                <ChevronDown className="w-4 h-4 text-[#4B5565]" strokeWidth={1.75} />
              )}
            </button>

            {showAdvanced && state && (
              <div className="p-4 bg-white space-y-4 text-xs">
                {/* Auto Vision Borrow */}
                <label className="flex items-start justify-between gap-3 cursor-pointer">
                  <div>
                    <div className="font-semibold text-[#0B0D12]">
                      {tx(
                        "Tự động mượn Key PDF/Vision khi dùng Model thuần văn bản",
                        "Auto-borrow PDF/Vision key when using text-only models"
                      )}
                    </div>
                    <p className="text-[11px] text-[#4B5565]">
                      {tx(
                        "Nếu model đang chọn không nhận lát cắt PDF thô (như DeepSeek), tự mượn key Gemini/ChatGPT/Claude sẵn có để đọc sơ đồ PDF.",
                        "When the active model cannot ingest raw PyMuPDF slices directly, borrow available Gemini/ChatGPT/Claude keys."
                      )}
                    </p>
                  </div>
                  <input
                    type="checkbox"
                    checked={state.vision_fallback_enabled}
                    onChange={async (e) => {
                      const updated = await updateLLMSettings({ vision_fallback_enabled: e.target.checked });
                      applyServerState(updated);
                    }}
                    className="mt-1 w-4 h-4 accent-[#1D4ED8]"
                  />
                </label>

                {/* Role Split */}
                <div className="pt-3 border-t border-[#E2E7F0] space-y-2.5">
                  <label className="flex items-start justify-between gap-3 cursor-pointer">
                    <div>
                      <div className="font-semibold text-[#0B0D12]">
                        {tx(
                          "Tách riêng Model Nạp tài liệu nhanh (Ingestion) & Model Giảng bài (Tutor)",
                          "Separate Fast Ingestion Model from Tutoring Model"
                        )}
                      </div>
                      <p className="text-[11px] text-[#4B5565]">
                        {tx(
                          "VD: Dùng nhiều key Gemini Flash để cắt PDF song song siêu tốc, còn Gia sư dùng Claude Sonnet 5.5 hoặc GPT-6.2.",
                          "e.g., Use pooled Gemini Flash keys for parallel PDF ingestion while tutoring with Claude Sonnet 5.5 or GPT-6.2."
                        )}
                      </p>
                    </div>
                    <input
                      type="checkbox"
                      checked={state.split_roles_enabled}
                      onChange={async (e) => {
                        const updated = await updateLLMSettings({ split_roles_enabled: e.target.checked });
                        applyServerState(updated);
                      }}
                      className="mt-1 w-4 h-4 accent-[#1D4ED8]"
                    />
                  </label>

                  {state.split_roles_enabled && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">
                      <select
                        value={state.ingestion_provider}
                        onChange={async (e) => {
                          const nextP = e.target.value;
                          const defM = state.providers.find((p) => p.id === nextP)?.default_model || "";
                          const updated = await updateLLMSettings({
                            ingestion_provider: nextP,
                            ingestion_model: defM,
                          });
                          applyServerState(updated);
                        }}
                        className="px-2.5 py-1.5 rounded-lg bg-[#F8FAFC] border border-[#CBD5E1] text-xs text-[#0B0D12]"
                      >
                        {state.providers.map((p) => (
                          <option key={p.id} value={p.id}>
                            {tx("Nạp file:", "Ingestion:")} {p.label}
                          </option>
                        ))}
                      </select>

                      <select
                        value={state.ingestion_model}
                        onChange={async (e) => {
                          const updated = await updateLLMSettings({ ingestion_model: e.target.value });
                          applyServerState(updated);
                        }}
                        className="px-2.5 py-1.5 rounded-lg bg-[#F8FAFC] border border-[#CBD5E1] text-xs font-mono text-[#0B0D12]"
                      >
                        {(
                          state.providers.find((p) => p.id === state.ingestion_provider)?.models || [
                            state.ingestion_model,
                          ]
                        ).map((m) => (
                          <option key={m} value={m}>
                            {m}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                </div>

                {/* RPM & Workers */}
                <div className="pt-3 border-t border-[#E2E7F0] grid grid-cols-1 sm:grid-cols-3 gap-2.5 items-end">
                  <div>
                    <label className="block text-[11px] font-semibold text-[#0B0D12] mb-1">
                      {tx("Trần RPM mỗi Key (0 = KGH)", "RPM Cap per Key (0 = Unlim)")}
                    </label>
                    <input
                      type="number"
                      min={0}
                      max={1000}
                      value={rpmDraft}
                      onChange={(e) => setRpmDraft(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg bg-[#F8FAFC] border border-[#CBD5E1] text-xs font-mono tabular-nums text-[#0B0D12]"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-[#0B0D12] mb-1">
                      {tx("Luồng PDF song song (Trống = Tự động)", "Parallel Workers (Blank = Auto)")}
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={16}
                      value={workersDraft}
                      onChange={(e) => setWorkersDraft(e.target.value)}
                      placeholder={tx(`Tự động (${state.effective_parallel_workers})`, `Auto (${state.effective_parallel_workers})`)}
                      className="w-full px-2.5 py-1.5 rounded-lg bg-[#F8FAFC] border border-[#CBD5E1] text-xs font-mono tabular-nums text-[#0B0D12]"
                    />
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleSaveThroughput}
                    className="px-3 py-1.5 rounded-lg bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-xs font-semibold transition-colors"
                  >
                    {tx("Lưu thông số tải", "Save Throughput")}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
