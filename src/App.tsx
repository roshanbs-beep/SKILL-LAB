import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  CheckSquare,
  ChevronDown,
  ChevronRight,
  Download,
  FileText,
  FlaskConical,
  History,
  Moon,
  RotateCcw,
  Settings,
  Square,
  Sun,
  Trash2,
  Upload,
} from 'lucide-react';

type ViewName = 'analyze' | 'history' | 'samples' | 'evaluation' | 'settings';
type LogSeverity = 'ERROR' | 'WARN' | 'INFO';

interface CondensedPattern {
  signature: string;
  level: LogSeverity;
  service: string | null;
  count: number;
  first_seen: string | null;
  last_seen: string | null;
  example_raw: string;
  stack_trace: string | null;
}

interface CondensedPayload {
  window: string;
  service: string;
  total_lines: number;
  patterns: CondensedPattern[];
  timeline_hints: string[];
}

interface TokenStats {
  raw_lines: number;
  filtered_lines: number;
  unique_patterns: number;
  patterns_kept: number;
  raw_tokens: number;
  condensed_tokens: number;
  reduction_pct: number;
  token_counting_method: string;
  truncated_long_lines: number;
  processing_ms: number;
}

interface TimelineEntry {
  time: string;
  severity: LogSeverity | string;
  event: string;
}

interface RootCauseEntry {
  rank: number;
  hypothesis: string;
  confidence: 'High' | 'Medium' | 'Low' | string;
  evidence: string[];
}

interface ValidationResult {
  is_valid: boolean;
  status: 'GROUNDED' | 'REVIEW_REQUIRED';
  errors: string[];
  warnings: string[];
}

interface AnalyzeResponse {
  id: string;
  created_at: string;
  timeline: TimelineEntry[];
  root_causes: RootCauseEntry[];
  next_steps: string[];
  validation: ValidationResult;
  condensed: CondensedPayload;
  stats: TokenStats;
  warnings: string[];
  provider: string;
  model_used: string;
}

interface PreprocessPreview {
  condensed: CondensedPayload;
  stats: TokenStats;
  warnings: string[];
}

interface SampleSummary {
  id: string;
  title: string;
  generated: boolean;
  line_count: number;
  service_hint: string | null;
  root_cause_label: string;
  description: string;
}

interface HistorySummary {
  id: string;
  created_at: string;
  service: string;
  window: string;
  raw_tokens: number;
  condensed_tokens: number;
  reduction_pct: number;
  status: 'GROUNDED' | 'REVIEW_REQUIRED';
  top_hypothesis: string;
  processing_ms: number;
  provider: string;
  model_used: string;
}

interface EvalReport {
  z_total_incidents: number;
  x_mean_reduction_pct: number;
  y_top1_correct: number | null;
  top3_correct: number | null;
  signal_survived_count: number;
  live_evaluated: boolean;
  note: string;
  incidents: Array<{
    id: string;
    planted_cause: string;
    predicted_top_cause: string;
    correct_top1: boolean | null;
    in_top3: boolean | null;
    signal_survived_compression: boolean;
    raw_tokens: number;
    condensed_tokens: number;
    reduction_pct: number;
    latency_ms: number;
  }>;
}

const MAX_FILE_BYTES = 5 * 1024 * 1024;
const ALLOWED_EXT = ['.log', '.txt', '.out', '.json', '.ndjson'];
const LOADING_STAGES = [
  'Parsing logs...',
  'Clustering patterns...',
  'Condensing...',
  'Asking the model...',
  'Validating response...',
];

function severityBadgeStyle(sev: string, dark: boolean): string {
  const s = sev.toUpperCase();
  if (s === 'ERROR') {
    return dark ? 'bg-red-950/60 text-red-300 border-red-800' : 'bg-red-50 text-red-700 border-red-200';
  }
  if (s === 'WARN') {
    return dark ? 'bg-amber-950/60 text-amber-300 border-amber-800' : 'bg-amber-50 text-amber-800 border-amber-200';
  }
  return dark ? 'bg-blue-950/60 text-blue-300 border-blue-800' : 'bg-blue-50 text-blue-800 border-blue-200';
}

function severityDotStyle(sev: string): string {
  const s = sev.toUpperCase();
  if (s === 'ERROR') return 'bg-red-600';
  if (s === 'WARN') return 'bg-amber-500';
  return 'bg-blue-600';
}

function confidenceStyle(conf: string, dark: boolean): string {
  const c = conf.toLowerCase();
  if (c === 'high') {
    return dark ? 'bg-red-950/60 text-red-300 border-red-800' : 'bg-red-50 text-red-800 border-red-200';
  }
  if (c === 'low') {
    return dark ? 'bg-slate-800 text-slate-300 border-slate-700' : 'bg-slate-100 text-slate-700 border-slate-200';
  }
  return dark ? 'bg-amber-950/60 text-amber-300 border-amber-800' : 'bg-amber-50 text-amber-800 border-amber-200';
}

export default function App() {
  const [view, setView] = useState<ViewName>('analyze');
  const [dark, setDark] = useState(false);

  const [samples, setSamples] = useState<SampleSummary[]>([]);
  const [selectedSampleId, setSelectedSampleId] = useState('');
  const [rawLogs, setRawLogs] = useState('');
  const [fileName, setFileName] = useState<string | null>(null);
  const [serviceFilter, setServiceFilter] = useState('payments-api');
  const [windowMinutes, setWindowMinutes] = useState('60');
  const [topN, setTopN] = useState('15');

  const [loading, setLoading] = useState(false);
  const [stageIdx, setStageIdx] = useState(0);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<AnalyzeResponse | null>(null);
  const [previewOnly, setPreviewOnly] = useState<PreprocessPreview | null>(null);
  const [expandedNodes, setExpandedNodes] = useState<Record<number, boolean>>({ 0: true });
  const [checkedSteps, setCheckedSteps] = useState<Record<number, boolean>>({});
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  const [historyRows, setHistoryRows] = useState<HistorySummary[]>([]);
  const [historySearch, setHistorySearch] = useState('');
  const [historyStatus, setHistoryStatus] = useState('');
  const [historySort, setHistorySort] = useState('newest');

  const [evalReport, setEvalReport] = useState<EvalReport | null>(null);
  const [healthInfo, setHealthInfo] = useState<Record<string, unknown> | null>(null);

  function showToast(msg: string) {
    setToastMsg(msg);
    setTimeout(() => setToastMsg((prev) => (prev === msg ? null : prev)), 3200);
  }

  useEffect(() => {
    fetch('/api/samples')
      .then((r) => (r.ok ? r.json() : []))
      .then((data) => {
        if (Array.isArray(data)) setSamples(data);
      })
      .catch(() => {});

    fetch('/api/health')
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data && typeof data === 'object') setHealthInfo(data);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!loading) return;
    setStageIdx(0);
    const id = setInterval(() => {
      setStageIdx((prev) => (prev < LOADING_STAGES.length - 1 ? prev + 1 : prev));
    }, 850);
    return () => clearInterval(id);
  }, [loading]);

  async function loadHistory() {
    const params = new URLSearchParams();
    if (historySearch.trim()) params.set('q', historySearch.trim());
    if (historyStatus) params.set('status', historyStatus);
    if (historySort) params.set('sort', historySort);
    try {
      const res = await fetch(`/api/analyses?${params.toString()}`);
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data)) setHistoryRows(data);
      }
    } catch {
      // ignore offline transient error
    }
  }

  async function loadEvaluation() {
    try {
      const res = await fetch('/api/evaluation');
      if (res.ok) {
        const data = await res.json();
        if (data && typeof data === 'object') setEvalReport(data);
      }
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    if (view === 'history') loadHistory();
    if (view === 'evaluation') loadEvaluation();
  }, [view, historySearch, historyStatus, historySort]);

  async function handleLoadSample(id: string) {
    if (!id) return;
    setErrorMsg(null);
    setFileName(null);
    setSelectedSampleId(id);
    try {
      const res = await fetch(`/api/samples/${encodeURIComponent(id)}`);
      if (!res.ok) {
        setErrorMsg('Failed to load sample incident.');
        return;
      }
      const data = await res.json();
      setRawLogs(typeof data?.raw_logs === 'string' ? data.raw_logs : '');
      setServiceFilter(typeof data?.service_hint === 'string' ? data.service_hint : '');
      setWindowMinutes('60');
      setResult(null);
      setPreviewOnly(null);
      setView('analyze');
      showToast(`Loaded generated sample: ${data?.title || id}`);
    } catch {
      setErrorMsg('Could not fetch sample incident from server.');
    }
  }

  function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    setErrorMsg(null);
    const file = e.target.files?.[0];
    if (!file) return;

    const lower = file.name.toLowerCase();
    if (!ALLOWED_EXT.some((ext) => lower.endsWith(ext))) {
      setErrorMsg('Unsupported file type. Upload a UTF-8 .log, .txt, .out, .json, or .ndjson file.');
      e.target.value = '';
      return;
    }
    if (file.size > MAX_FILE_BYTES) {
      setErrorMsg(`File exceeds maximum allowed size of ${MAX_FILE_BYTES} bytes (5 MB).`);
      e.target.value = '';
      return;
    }

    const reader = new FileReader();
    reader.onload = () => {
      const text = typeof reader.result === 'string' ? reader.result : '';
      if (text.includes('\u0000')) {
        setErrorMsg('Binary files are not supported. Upload a plain text log file.');
        return;
      }
      setFileName(file.name);
      setRawLogs(text);
    };
    reader.onerror = () => setErrorMsg('Failed to read selected file.');
    reader.readAsText(file);
  }

  async function handleAnalyze() {
    setErrorMsg(null);
    if (!rawLogs.trim()) {
      setErrorMsg('Paste log lines or upload a .log/.txt file before analyzing.');
      return;
    }

    setLoading(true);
    setResult(null);
    setPreviewOnly(null);
    try {
      const res = await fetch('/api/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          raw_logs: rawLogs,
          service_filter: serviceFilter.trim() || null,
          time_window_minutes: windowMinutes ? Number(windowMinutes) : null,
          top_n: Math.min(50, Math.max(1, Number(topN) || 15)),
        }),
      });
      const rawText = await res.text();
      let data: any = null;
      try {
        data = rawText ? JSON.parse(rawText) : null;
      } catch {
        data = null;
      }

      if (!res.ok) {
        setErrorMsg(data?.detail || `Analysis failed (HTTP ${res.status}).`);
        return;
      }

      if (
        !data ||
        typeof data !== 'object' ||
        !data.stats ||
        !data.condensed ||
        !data.validation ||
        !Array.isArray(data.timeline) ||
        !Array.isArray(data.root_causes) ||
        !Array.isArray(data.next_steps)
      ) {
        setErrorMsg(data?.detail || 'Server returned an incomplete analysis response. Please retry.');
        return;
      }

      setResult({
        id: String(data.id || ''),
        created_at: String(data.created_at || ''),
        timeline: data.timeline,
        root_causes: data.root_causes,
        next_steps: data.next_steps,
        validation: {
          is_valid: Boolean(data.validation.is_valid),
          status: data.validation.status === 'GROUNDED' ? 'GROUNDED' : 'REVIEW_REQUIRED',
          errors: Array.isArray(data.validation.errors) ? data.validation.errors : [],
          warnings: Array.isArray(data.validation.warnings) ? data.validation.warnings : [],
        },
        condensed: data.condensed,
        stats: data.stats,
        warnings: Array.isArray(data.warnings) ? data.warnings : [],
        provider: String(data.provider || 'gemini'),
        model_used: String(data.model_used || 'gemini-4-hydrogen'),
      });
      setExpandedNodes({ 0: true });
      setCheckedSteps({});
      showToast(`Analysis completed (${data.validation.status})`);
    } catch {
      setErrorMsg('Network error reaching the analysis server.');
    } finally {
      setLoading(false);
    }
  }

  async function handlePreprocessPreview() {
    setErrorMsg(null);
    if (!rawLogs.trim()) {
      setErrorMsg('Paste logs to preview pre-processing condensation.');
      return;
    }
    try {
      const res = await fetch('/api/preprocess', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          raw_logs: rawLogs,
          service_filter: serviceFilter.trim() || null,
          time_window_minutes: windowMinutes ? Number(windowMinutes) : null,
          top_n: Math.min(50, Math.max(1, Number(topN) || 15)),
        }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.stats || !data?.condensed) {
        setErrorMsg(data?.detail || 'Pre-processing failed.');
        return;
      }
      setResult(null);
      setPreviewOnly({
        condensed: data.condensed,
        stats: data.stats,
        warnings: Array.isArray(data.warnings) ? data.warnings : [],
      });
      showToast(`Condensed to ${data.stats.reduction_pct}% fewer tokens`);
    } catch {
      setErrorMsg('Could not reach /api/preprocess.');
    }
  }

  function handleReset() {
    setRawLogs('');
    setFileName(null);
    setSelectedSampleId('');
    setServiceFilter('payments-api');
    setWindowMinutes('60');
    setTopN('15');
    setErrorMsg(null);
    setResult(null);
    setPreviewOnly(null);
    setCheckedSteps({});
  }

  function toggleAllTimeline(expanded: boolean) {
    if (!result) return;
    const next: Record<number, boolean> = {};
    (result.timeline ?? []).forEach((_, idx) => {
      next[idx] = expanded;
    });
    setExpandedNodes(next);
  }

  const cardCls = dark ? 'rounded-xl border border-slate-800 bg-slate-900 p-5' : 'rounded-xl border border-slate-200 bg-white p-5';
  const inputCls = dark
    ? 'h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 text-xs text-slate-100 focus:border-blue-500 focus:outline-none'
    : 'h-9 w-full rounded-lg border border-slate-200 bg-white px-3 text-xs text-slate-900 focus:border-blue-600 focus:outline-none';
  const mutedText = dark ? 'text-slate-400' : 'text-slate-500';
  const activeStats = result?.stats || previewOnly?.stats || null;
  const activeCondensed = result?.condensed || previewOnly?.condensed || null;
  const activeWarnings = result?.warnings ?? previewOnly?.warnings ?? [];

  return (
    <div className={dark ? 'flex min-h-screen bg-slate-950 text-slate-100' : 'flex min-h-screen bg-slate-50 text-slate-900'}>
      <aside className={`w-56 shrink-0 border-r p-4 flex flex-col justify-between ${dark ? 'border-slate-800 bg-slate-900' : 'border-slate-200 bg-white'}`}>
        <div>
          <div className="mb-6 px-2">
            <div className="text-lg font-bold tracking-tight">LogLens</div>
            <div className={`text-xs ${mutedText}`}>On-Call Triage</div>
          </div>
          <nav className="flex flex-col gap-1">
            {[
              { id: 'analyze' as const, label: 'Analyze', icon: Activity },
              { id: 'history' as const, label: 'History', icon: History },
              { id: 'samples' as const, label: 'Sample Incidents', icon: FlaskConical },
              { id: 'evaluation' as const, label: 'Evaluation', icon: BarChart3 },
              { id: 'settings' as const, label: 'Settings', icon: Settings },
            ].map((item) => {
              const Icon = item.icon;
              const active = view === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setView(item.id)}
                  className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs font-semibold transition-colors cursor-pointer ${
                    active
                      ? dark
                        ? 'bg-blue-950/70 text-blue-300'
                        : 'bg-blue-50 text-blue-700'
                      : dark
                      ? 'text-slate-300 hover:bg-slate-800'
                      : 'text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  <span>{item.label}</span>
                </button>
              );
            })}
          </nav>
        </div>

        <button
          type="button"
          onClick={() => setDark((d) => !d)}
          className={`flex items-center justify-center gap-2 rounded-lg border px-3 py-2 text-xs font-semibold cursor-pointer ${
            dark ? 'border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700' : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-100'
          }`}
        >
          {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          <span>{dark ? 'Light Mode' : 'Dark Mode'}</span>
        </button>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className={`flex items-center justify-between border-b px-6 py-3.5 ${dark ? 'border-slate-800 bg-slate-900' : 'border-slate-200 bg-white'}`}>
          <div className="flex items-baseline gap-3">
            <h1 className="text-base font-bold">
              {view === 'analyze' && 'Analyze Incident'}
              {view === 'history' && 'Analysis History'}
              {view === 'samples' && 'Sample Incidents'}
              {view === 'evaluation' && 'Evaluation Benchmark'}
              {view === 'settings' && 'Settings & Health'}
            </h1>
            {healthInfo && (
              <span className={`font-mono text-xs ${mutedText}`}>
                Provider: {String(healthInfo.provider || 'gemini')} · Model: {String(healthInfo.model || 'gemini-4-hydrogen')}
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={handleReset}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold cursor-pointer ${
              dark ? 'border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700' : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-100'
            }`}
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Reset
          </button>
        </header>

        {toastMsg && (
          <div className="fixed bottom-4 right-4 z-50 rounded-lg bg-slate-900 px-4 py-2.5 text-xs font-medium text-white shadow-lg border border-slate-700">
            {toastMsg}
          </div>
        )}

        <main className="p-6 flex-1">
          {view === 'analyze' && (
            <div className="grid grid-cols-1 gap-6 xl:grid-cols-2 items-start">
              <section className={cardCls}>
                <h2 className="text-sm font-bold">Incident Log Analyzer</h2>
                <p className={`mt-0.5 text-xs ${mutedText}`}>
                  Paste raw logs or upload a file. Pre-processing deduplicates, clusters, and extracts stack traces locally.
                </p>

                <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-[1fr_auto]">
                  <div>
                    <label htmlFor="sample-select" className={`mb-1 block text-xs font-semibold ${mutedText}`}>
                      Load sample incident
                    </label>
                    <select
                      id="sample-select"
                      value={selectedSampleId}
                      onChange={(e) => handleLoadSample(e.target.value)}
                      className={inputCls}
                    >
                      <option value="">Select generated incident...</option>
                      {samples.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.title} [Generated]
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <span className={`mb-1 block text-xs font-semibold ${mutedText}`}>Upload .log file</span>
                    <label
                      className={`inline-flex h-9 cursor-pointer items-center gap-2 rounded-lg border border-dashed px-3 text-xs font-medium ${
                        dark ? 'border-slate-700 bg-slate-950 text-slate-300' : 'border-slate-300 bg-slate-50 text-slate-700'
                      }`}
                    >
                      <Upload className="h-3.5 w-3.5" />
                      <span>Choose file</span>
                      <input
                        type="file"
                        accept=".log,.txt,.out,.json,.ndjson,text/plain,application/json"
                        onChange={handleFileChange}
                        className="sr-only"
                      />
                    </label>
                  </div>
                </div>

                {fileName && (
                  <div className={`mt-2 inline-flex items-center gap-1.5 rounded border px-2 py-1 font-mono text-xs ${dark ? 'border-blue-800 bg-blue-950/50 text-blue-300' : 'border-blue-200 bg-blue-50 text-blue-800'}`}>
                    <FileText className="h-3.5 w-3.5" />
                    <span>{fileName}</span>
                  </div>
                )}

                <div className="mt-3">
                  <label htmlFor="log-input" className={`mb-1 block text-xs font-semibold ${mutedText}`}>
                    Logs
                  </label>
                  <textarea
                    id="log-input"
                    value={rawLogs}
                    onChange={(e) => {
                      setRawLogs(e.target.value);
                      if (fileName) setFileName(null);
                    }}
                    spellCheck={false}
                    placeholder="Paste nginx, Python, or DB logs here..."
                    className={`min-h-[260px] w-full resize-y rounded-lg border p-3 font-mono text-xs leading-relaxed focus:outline-none ${
                      dark
                        ? 'border-slate-700 bg-slate-950 text-slate-100 focus:border-blue-500'
                        : 'border-slate-200 bg-slate-50 text-slate-900 focus:border-blue-600'
                    }`}
                  />
                </div>

                <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div>
                    <label htmlFor="service-input" className={`mb-1 block text-xs font-semibold ${mutedText}`}>
                      Service
                    </label>
                    <input
                      id="service-input"
                      type="text"
                      value={serviceFilter}
                      onChange={(e) => setServiceFilter(e.target.value)}
                      placeholder="all or service name"
                      maxLength={120}
                      className={inputCls}
                    />
                  </div>
                  <div>
                    <label htmlFor="window-select" className={`mb-1 block text-xs font-semibold ${mutedText}`}>
                      Window
                    </label>
                    <select id="window-select" value={windowMinutes} onChange={(e) => setWindowMinutes(e.target.value)} className={inputCls}>
                      <option value="15">Last 15 min</option>
                      <option value="60">Last 1 hour</option>
                      <option value="360">Last 6 hours</option>
                      <option value="1440">Last 24 hours</option>
                      <option value="">All</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="topn-input" className={`mb-1 block text-xs font-semibold ${mutedText}`}>
                      Top-N patterns
                    </label>
                    <input
                      id="topn-input"
                      type="number"
                      min={1}
                      max={50}
                      value={topN}
                      onChange={(e) => setTopN(e.target.value)}
                      className={inputCls}
                    />
                  </div>
                </div>

                <div className="mt-4 flex flex-wrap gap-2.5">
                  <button
                    type="button"
                    disabled={loading}
                    onClick={handleAnalyze}
                    className="flex-1 rounded-lg bg-blue-700 px-4 py-2.5 text-xs font-semibold text-white hover:bg-blue-800 disabled:opacity-60 cursor-pointer"
                  >
                    {loading ? 'Analyzing...' : 'Analyze incident'}
                  </button>
                  <button
                    type="button"
                    disabled={loading}
                    onClick={handlePreprocessPreview}
                    className={`rounded-lg border px-3.5 py-2.5 text-xs font-semibold cursor-pointer ${
                      dark ? 'border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700' : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    Preview condensation
                  </button>
                </div>

                {loading && (
                  <div className={`mt-3 flex items-center gap-2.5 rounded-lg border px-3 py-2 text-xs ${dark ? 'border-slate-700 bg-slate-950 text-slate-300' : 'border-slate-200 bg-slate-50 text-slate-700'}`}>
                    <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-blue-600 border-t-transparent" />
                    <span className="font-mono">{LOADING_STAGES[stageIdx]}</span>
                  </div>
                )}

                {errorMsg && (
                  <div role="alert" className="mt-3 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-800">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                    <span>{errorMsg}</span>
                  </div>
                )}

                {(activeWarnings?.length ?? 0) > 0 && (
                  <div role="status" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-800">
                    {(activeWarnings ?? []).join(' ')}
                  </div>
                )}
              </section>

              <section className={cardCls}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h2 className="text-sm font-bold">Incident Log Analyzer: Result</h2>
                    <p className={`mt-0.5 text-xs ${mutedText}`}>
                      {result
                        ? `ID: ${result.id} · Provider: ${result.provider} (${result.model_used})`
                        : previewOnly
                        ? 'Pre-processing preview (LLM not called).'
                        : 'Run an analysis to view timeline, ranked hypotheses, and token reduction metrics.'}
                    </p>
                  </div>
                  {result && (
                    <div className="flex items-center gap-2">
                      <a
                        href={`/api/analyses/${encodeURIComponent(result.id)}/export/json`}
                        className={`inline-flex items-center gap-1 rounded border px-2.5 py-1 text-xs font-semibold ${
                          dark ? 'border-slate-700 text-slate-200 hover:bg-slate-800' : 'border-slate-200 text-slate-700 hover:bg-slate-100'
                        }`}
                      >
                        <Download className="h-3 w-3" />
                        JSON
                      </a>
                      <a
                        href={`/api/analyses/${encodeURIComponent(result.id)}/export/csv`}
                        className={`inline-flex items-center gap-1 rounded border px-2.5 py-1 text-xs font-semibold ${
                          dark ? 'border-slate-700 text-slate-200 hover:bg-slate-800' : 'border-slate-200 text-slate-700 hover:bg-slate-100'
                        }`}
                      >
                        <Download className="h-3 w-3" />
                        CSV
                      </a>
                    </div>
                  )}
                </div>

                {!result && !previewOnly && (
                  <div className={`mt-6 rounded-lg border border-dashed p-8 text-center text-xs ${dark ? 'border-slate-700 text-slate-400' : 'border-slate-200 text-slate-500'}`}>
                    No analysis rendered yet. Paste logs or load one of the 8 generated sample incidents on the left.
                  </div>
                )}

                {result && (
                  <div
                    className={`mt-4 rounded-lg border p-3 text-xs ${
                      result.validation.status === 'GROUNDED'
                        ? dark
                          ? 'border-emerald-800 bg-emerald-950/40 text-emerald-300'
                          : 'border-emerald-200 bg-emerald-50 text-emerald-900'
                        : dark
                        ? 'border-amber-800 bg-amber-950/40 text-amber-300'
                        : 'border-amber-200 bg-amber-50 text-amber-900'
                    }`}
                  >
                    <div className="flex items-center gap-1.5 font-semibold">
                      <CheckCircle2 className="h-4 w-4" />
                      <span>Rule-based validation: {result.validation.status}</span>
                    </div>
                    {((result.validation.errors?.length ?? 0) > 0 || (result.validation.warnings?.length ?? 0) > 0) && (
                      <ul className="mt-1.5 list-disc pl-5 space-y-0.5">
                        {[...(result.validation.errors ?? []), ...(result.validation.warnings ?? [])].map((issue, i) => (
                          <li key={i}>{issue}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}

                {activeStats && (
                  <div className={`mt-4 grid grid-cols-2 gap-3 rounded-lg p-3.5 sm:grid-cols-5 ${dark ? 'bg-slate-950' : 'bg-slate-100'}`}>
                    <div>
                      <div className={`text-[11px] ${mutedText}`}>Raw tokens</div>
                      <div className="font-mono text-sm font-semibold tabular-nums">{activeStats.raw_tokens}</div>
                    </div>
                    <div>
                      <div className={`text-[11px] ${mutedText}`}>Condensed</div>
                      <div className="font-mono text-sm font-semibold tabular-nums">{activeStats.condensed_tokens}</div>
                    </div>
                    <div>
                      <div className={`text-[11px] ${mutedText}`}>Reduction</div>
                      <div className="font-mono text-sm font-semibold tabular-nums text-blue-600">{activeStats.reduction_pct}%</div>
                    </div>
                    <div>
                      <div className={`text-[11px] ${mutedText}`}>Patterns kept</div>
                      <div className="font-mono text-sm font-semibold tabular-nums">
                        {activeStats.patterns_kept} / {activeStats.unique_patterns}
                      </div>
                    </div>
                    <div>
                      <div className={`text-[11px] ${mutedText}`}>Pre-process</div>
                      <div className="font-mono text-sm font-semibold tabular-nums">{activeStats.processing_ms} ms</div>
                    </div>
                  </div>
                )}

                {result && (
                  <>
                    <div className="mt-5">
                      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                        <h3 className="text-xs font-bold uppercase tracking-wider">Incident timeline</h3>
                        <div className="flex items-center gap-2 text-[11px]">
                          <span className={`rounded border px-1.5 py-0.5 font-mono font-semibold ${severityBadgeStyle('ERROR', dark)}`}>ERROR</span>
                          <span className={`rounded border px-1.5 py-0.5 font-mono font-semibold ${severityBadgeStyle('WARN', dark)}`}>WARN</span>
                          <span className={`rounded border px-1.5 py-0.5 font-mono font-semibold ${severityBadgeStyle('INFO', dark)}`}>INFO</span>
                          <button type="button" onClick={() => toggleAllTimeline(true)} className="text-blue-600 hover:underline cursor-pointer">
                            Expand all
                          </button>
                          <button type="button" onClick={() => toggleAllTimeline(false)} className="text-blue-600 hover:underline cursor-pointer">
                            Collapse all
                          </button>
                        </div>
                      </div>
                      <ol className={`ml-2 flex flex-col gap-2 border-l pl-4 ${dark ? 'border-slate-800' : 'border-slate-200'}`}>
                        {(result.timeline ?? []).map((ev, idx) => {
                          const isOpen = !!expandedNodes[idx];
                          return (
                            <li key={idx} className={`relative rounded-lg border ${dark ? 'border-slate-800 bg-slate-950' : 'border-slate-200 bg-white'}`}>
                              <span
                                aria-hidden="true"
                                className={`absolute -left-[22px] top-3.5 h-2.5 w-2.5 rounded-full ${severityDotStyle(ev.severity)}`}
                              />
                              <button
                                type="button"
                                aria-expanded={isOpen}
                                onClick={() => setExpandedNodes((prev) => ({ ...prev, [idx]: !prev[idx] }))}
                                className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs cursor-pointer"
                              >
                                <div className="flex items-center gap-2">
                                  <span className={`font-mono tabular-nums ${mutedText}`}>{ev.time}</span>
                                  <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${severityBadgeStyle(ev.severity, dark)}`}>
                                    {String(ev.severity || 'INFO').toUpperCase()}
                                  </span>
                                </div>
                                {isOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                              </button>
                              {isOpen && (
                                <div className={`border-t px-3 py-2 text-xs leading-relaxed ${dark ? 'border-slate-800 text-slate-300' : 'border-slate-100 text-slate-700'}`}>
                                  {ev.event}
                                </div>
                              )}
                            </li>
                          );
                        })}
                      </ol>
                    </div>

                    <div className="mt-5">
                      <h3 className="mb-2.5 text-xs font-bold uppercase tracking-wider">Likely root causes</h3>
                      <ol className="flex flex-col gap-2.5">
                        {(result.root_causes ?? []).map((rc) => (
                          <li key={rc.rank} className={`rounded-lg border p-3.5 ${dark ? 'border-slate-800 bg-slate-950' : 'border-slate-200 bg-white'}`}>
                            <div className="flex items-start justify-between gap-2">
                              <span className="text-xs font-semibold">
                                {rc.rank}. {rc.hypothesis}
                              </span>
                              <span className={`shrink-0 rounded border px-2 py-0.5 text-[11px] font-semibold ${confidenceStyle(rc.confidence, dark)}`}>
                                {rc.confidence}
                              </span>
                            </div>
                            {(rc.evidence?.length ?? 0) > 0 && (
                              <ul className={`mt-2 list-disc space-y-0.5 pl-4 text-xs ${mutedText}`}>
                                {(rc.evidence ?? []).map((evStr, i) => (
                                  <li key={i}>{evStr}</li>
                                ))}
                              </ul>
                            )}
                          </li>
                        ))}
                      </ol>
                    </div>

                    <div className="mt-5">
                      <h3 className="mb-2.5 text-xs font-bold uppercase tracking-wider">Suggested next steps</h3>
                      <ul className="flex flex-col gap-2">
                        {(result.next_steps ?? []).map((step, idx) => {
                          const checked = !!checkedSteps[idx];
                          return (
                            <li key={idx} className={`rounded-lg border p-2.5 ${dark ? 'border-slate-800 bg-slate-950' : 'border-slate-200 bg-white'}`}>
                              <button
                                type="button"
                                onClick={() => setCheckedSteps((prev) => ({ ...prev, [idx]: !prev[idx] }))}
                                className="flex w-full items-start gap-2 text-left text-xs cursor-pointer"
                              >
                                {checked ? (
                                  <CheckSquare className="mt-0.5 h-4 w-4 shrink-0 text-blue-600" />
                                ) : (
                                  <Square className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
                                )}
                                <span className={checked ? 'line-through opacity-50' : ''}>{step}</span>
                              </button>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  </>
                )}

                {activeCondensed && (
                  <details className={`mt-5 rounded-lg border p-3 ${dark ? 'border-slate-800 bg-slate-950' : 'border-slate-200 bg-slate-50'}`}>
                    <summary className="cursor-pointer text-xs font-semibold">What the model saw (condensed JSON)</summary>
                    <pre className="mt-2 max-h-80 overflow-auto font-mono text-[11px] leading-relaxed">
                      {JSON.stringify(activeCondensed, null, 2)}
                    </pre>
                  </details>
                )}
              </section>
            </div>
          )}

          {view === 'history' && (
            <section className={cardCls}>
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-bold">Analysis History</h2>
                  <p className={`text-xs ${mutedText}`}>Saved analyses (no raw logs stored).</p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <input
                    type="text"
                    value={historySearch}
                    onChange={(e) => setHistorySearch(e.target.value)}
                    placeholder="Search..."
                    className={`h-8 rounded-lg border px-2.5 text-xs ${dark ? 'border-slate-700 bg-slate-950' : 'border-slate-200 bg-white'}`}
                  />
                  <select
                    value={historyStatus}
                    onChange={(e) => setHistoryStatus(e.target.value)}
                    className={`h-8 rounded-lg border px-2 text-xs ${dark ? 'border-slate-700 bg-slate-950' : 'border-slate-200 bg-white'}`}
                  >
                    <option value="">All statuses</option>
                    <option value="GROUNDED">GROUNDED</option>
                    <option value="REVIEW_REQUIRED">REVIEW_REQUIRED</option>
                  </select>
                  <select
                    value={historySort}
                    onChange={(e) => setHistorySort(e.target.value)}
                    className={`h-8 rounded-lg border px-2 text-xs ${dark ? 'border-slate-700 bg-slate-950' : 'border-slate-200 bg-white'}`}
                  >
                    <option value="newest">Newest</option>
                    <option value="oldest">Oldest</option>
                    <option value="reduction_desc">Highest reduction %</option>
                  </select>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className={`border-b ${dark ? 'border-slate-800 text-slate-400' : 'border-slate-200 text-slate-500'}`}>
                      <th className="py-2 pr-3">Time</th>
                      <th className="py-2 pr-3">Service</th>
                      <th className="py-2 pr-3">Top Hypothesis</th>
                      <th className="py-2 pr-3">Reduction</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {historyRows.length === 0 ? (
                      <tr>
                        <td colSpan={6} className={`py-6 text-center ${mutedText}`}>
                          No saved analyses yet. Run an analysis in the Analyze view.
                        </td>
                      </tr>
                    ) : (
                      historyRows.map((row) => (
                        <tr key={row.id} className={`border-b ${dark ? 'border-slate-800' : 'border-slate-100'}`}>
                          <td className="py-2.5 pr-3 font-mono">{row.created_at}</td>
                          <td className="py-2.5 pr-3 font-mono">{row.service}</td>
                          <td className="py-2.5 pr-3">{row.top_hypothesis}</td>
                          <td className="py-2.5 pr-3 font-mono">{row.reduction_pct}%</td>
                          <td className="py-2.5 pr-3 font-mono">{row.status}</td>
                          <td className="py-2.5 flex items-center gap-2">
                            <button
                              type="button"
                              onClick={async () => {
                                const r = await fetch(`/api/analyses/${encodeURIComponent(row.id)}`);
                                if (r.ok) {
                                  const detail = await r.json();
                                  if (detail?.result) {
                                    setResult(detail.result);
                                    setView('analyze');
                                  }
                                }
                              }}
                              className="text-blue-600 hover:underline cursor-pointer"
                            >
                              View
                            </button>
                            <button
                              type="button"
                              onClick={async () => {
                                await fetch(`/api/analyses/${encodeURIComponent(row.id)}`, { method: 'DELETE' });
                                loadHistory();
                              }}
                              className="text-red-600 hover:underline inline-flex items-center gap-1 cursor-pointer"
                            >
                              <Trash2 className="h-3 w-3" />
                              Delete
                            </button>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {view === 'samples' && (
            <section className={cardCls}>
              <h2 className="text-sm font-bold">Generated Sample Incidents (8 Planted Outages)</h2>
              <p className={`mt-0.5 text-xs ${mutedText}`}>
                Synthetic 3,200–3,735 line logs generated with a fixed seed (seed=42). Clearly marked as generated sample data.
              </p>
              <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
                {samples.map((s) => (
                  <div key={s.id} className={`flex flex-col justify-between rounded-lg border p-4 ${dark ? 'border-slate-800 bg-slate-950' : 'border-slate-200 bg-slate-50/50'}`}>
                    <div>
                      <span className={`inline-block rounded border px-2 py-0.5 font-mono text-[10px] font-semibold ${dark ? 'border-slate-700 text-slate-300' : 'border-slate-200 bg-white text-slate-600'}`}>
                        Generated sample data · {s.line_count} lines
                      </span>
                      <h3 className="mt-2 text-xs font-bold">{s.title}</h3>
                      <p className={`mt-1 text-xs leading-relaxed ${mutedText}`}>{s.description}</p>
                      <p className={`mt-2 font-mono text-[11px] ${mutedText}`}>Planted cause: {s.root_cause_label}</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleLoadSample(s.id)}
                      className="mt-3 rounded-lg bg-blue-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-800 cursor-pointer"
                    >
                      Load in Console
                    </button>
                  </div>
                ))}
              </div>
            </section>
          )}

          {view === 'evaluation' && (
            <section className={cardCls}>
              <h2 className="text-sm font-bold">Benchmark Evaluation (X, Y, Z)</h2>
              <p className={`mt-0.5 text-xs ${mutedText}`}>{evalReport?.note || 'Loading evaluation report...'}</p>

              {evalReport && (
                <>
                  <div className={`mt-4 grid grid-cols-2 gap-3 rounded-lg p-3.5 sm:grid-cols-5 ${dark ? 'bg-slate-950' : 'bg-slate-100'}`}>
                    <div>
                      <div className={`text-[11px] ${mutedText}`}>Mean Reduction (X)</div>
                      <div className="font-mono text-sm font-semibold text-blue-600">{evalReport.x_mean_reduction_pct}%</div>
                    </div>
                    <div>
                      <div className={`text-[11px] ${mutedText}`}>Top-1 (Y / Z)</div>
                      <div className="font-mono text-sm font-semibold">
                        {evalReport.y_top1_correct ?? 'Not run'} / {evalReport.z_total_incidents}
                      </div>
                    </div>
                    <div>
                      <div className={`text-[11px] ${mutedText}`}>Top-3 Accuracy</div>
                      <div className="font-mono text-sm font-semibold">
                        {evalReport.top3_correct ?? 'Not run'} / {evalReport.z_total_incidents}
                      </div>
                    </div>
                    <div>
                      <div className={`text-[11px] ${mutedText}`}>Signal Survived</div>
                      <div className="font-mono text-sm font-semibold">
                        {evalReport.signal_survived_count} / {evalReport.z_total_incidents}
                      </div>
                    </div>
                    <div>
                      <div className={`text-[11px] ${mutedText}`}>Live Evaluated</div>
                      <div className="font-mono text-sm font-semibold">{evalReport.live_evaluated ? 'Yes' : 'No'}</div>
                    </div>
                  </div>

                  <div className="mt-4 overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className={`border-b ${dark ? 'border-slate-800 text-slate-400' : 'border-slate-200 text-slate-500'}`}>
                          <th className="py-2 pr-3">Incident</th>
                          <th className="py-2 pr-3">Planted Cause</th>
                          <th className="py-2 pr-3">Predicted</th>
                          <th className="py-2 pr-3">Signal Kept</th>
                          <th className="py-2 pr-3">Raw Tokens</th>
                          <th className="py-2 pr-3">Condensed</th>
                          <th className="py-2">Reduction</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(evalReport.incidents ?? []).map((r) => (
                          <tr key={r.id} className={`border-b ${dark ? 'border-slate-800' : 'border-slate-100'}`}>
                            <td className="py-2 pr-3 font-mono">{r.id}</td>
                            <td className="py-2 pr-3">{r.planted_cause}</td>
                            <td className="py-2 pr-3">{r.predicted_top_cause}</td>
                            <td className="py-2 pr-3 font-mono">{r.signal_survived_compression ? 'Yes' : 'No'}</td>
                            <td className="py-2 pr-3 font-mono">{r.raw_tokens}</td>
                            <td className="py-2 pr-3 font-mono">{r.condensed_tokens}</td>
                            <td className="py-2 font-mono">{r.reduction_pct}%</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </section>
          )}

          {view === 'settings' && (
            <section className={`${cardCls} max-w-xl`}>
              <h2 className="text-sm font-bold">Server Health & Configuration</h2>
              <p className={`mt-1 text-xs ${mutedText}`}>
                Preview runtime connects to the Express + Gemini backend on port 3000; standalone Python deployments run FastAPI (`uvicorn backend.app.main:app --port 8000`) with configurable `API_BASE` in `frontend/`.
              </p>
              <button
                type="button"
                onClick={async () => {
                  const res = await fetch('/api/health');
                  const data = await res.json().catch(() => null);
                  if (data) setHealthInfo(data);
                }}
                className="mt-4 rounded-lg bg-blue-700 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-800 cursor-pointer"
              >
                Refresh /api/health
              </button>
              {healthInfo && (
                <pre className={`mt-4 rounded-lg border p-3 font-mono text-xs ${dark ? 'border-slate-800 bg-slate-950' : 'border-slate-200 bg-slate-50'}`}>
                  {JSON.stringify(healthInfo, null, 2)}
                </pre>
              )}
            </section>
          )}
        </main>
      </div>
    </div>
  );
}
