import { AnimatePresence, motion } from 'framer-motion';
import { AlertTriangle, ChevronRight, Menu, PanelRight, X } from 'lucide-react';
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import AgentNetwork from '../components/AgentNetwork';
import Composer, { type InputMode, type VoiceState } from '../components/Composer';
import type { CoreMode } from '../components/CoreScene';
import Inspector, { type InspectorTab } from '../components/Inspector';
import Rail, { ChefMark } from '../components/Rail';
import SettingsSheet from '../components/SettingsSheet';
import Thread, { spokenSummary } from '../components/Thread';
import Toasts from '../components/Toasts';
import { useRecorder } from '../hooks/useRecorder';
import { useRun } from '../hooks/useRun';
import { useSettings } from '../hooks/useSettings';
import { useSpeaker } from '../hooks/useSpeaker';
import { useToasts } from '../hooks/useToasts';
import { AGENTS, AGENT_BY_ID } from '../lib/agents';
import { api } from '../lib/api';
import { useAuth } from '../lib/auth';
import { STATUS_META } from '../lib/format';
import { taskProgress } from '../lib/runReducer';
import type { AgentId, ChefEvent, ProjectCard, ProjectDetail, PublicConfig } from '../lib/types';

const CoreScene = lazy(() => import('../components/CoreScene'));

const EXAMPLES = [
  'A pomodoro timer with task list and local storage, in HTML, CSS and JavaScript',
  'A FastAPI service for bookmarks with SQLite, tags and search',
  'A Python CLI that renames photos by the date they were taken',
];

export default function Workspace() {
  const { me, refresh: refreshAuth, logout } = useAuth();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const isAdmin = me?.user.role === 'admin';
  const keyReady = isAdmin || (!!me?.api_key.configured && me.api_key.status !== 'invalid');
  const { settings, update } = useSettings();
  const { toasts, push, dismiss } = useToasts();
  const recorder = useRecorder();
  const speaker = useSpeaker();

  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [serverOnline, setServerOnline] = useState<boolean | null>(null);
  const [projects, setProjects] = useState<ProjectCard[]>([]);
  const [projectsLoading, setProjectsLoading] = useState(true);
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [selectedAgent, setSelectedAgent] = useState<AgentId | null>(null);
  const [tab, setTab] = useState<InspectorTab>('activity');
  const [openFile, setOpenFile] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [mode, setMode] = useState<InputMode>('type');
  const [transcribing, setTranscribing] = useState(false);
  const [voicePrompts, setVoicePrompts] = useState<Set<string>>(new Set());
  const [speakingId, setSpeakingId] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [railOpen, setRailOpen] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [flash, setFlash] = useState<'success' | 'error' | null>(null);

  const lastViaRef = useRef<'text' | 'voice'>('text');
  const currentIdRef = useRef<string | null>(null);
  currentIdRef.current = currentId;
  const refreshTimer = useRef<number | undefined>(undefined);

  // ── Data loading ──────────────────────────────────────────────────────────
  const refreshProjects = useCallback(async () => {
    try {
      setProjects(await api.projects());
      setServerOnline(true);
    } catch {
      setServerOnline(false);
    } finally {
      setProjectsLoading(false);
    }
  }, []);

  const loadProject = useCallback(async (id: string) => {
    try {
      const detail = await api.project(id);
      if (currentIdRef.current === id) setProject(detail);
    } catch (e) {
      push('error', (e as Error).message);
    }
  }, [push]);

  useEffect(() => {
    api.config().then((c) => { setConfig(c); setServerOnline(true); }).catch(() => setServerOnline(false));
    refreshProjects();
  }, [refreshProjects]);

  // ── Speech output ─────────────────────────────────────────────────────────
  const speak = useCallback(async (id: string, text: string) => {
    setSpeakingId(id);
    try {
      await speaker.speak(text, settings.voice);
    } catch (e) {
      setSpeakingId(null);
      push('error', (e as Error).message || 'Could not play the spoken reply.');
    }
  }, [speaker, settings.voice, push]);

  useEffect(() => {
    if (!speaker.speaking && !speaker.loading) setSpeakingId(null);
  }, [speaker.speaking, speaker.loading]);

  // ── Run events (side effects only; state lives in the reducer) ────────────
  const onEvent = useCallback((e: ChefEvent) => {
    switch (e.type) {
      case 'run_started':
        if (currentIdRef.current !== e.project_id) {
          currentIdRef.current = e.project_id;
          setCurrentId(e.project_id);
        }
        loadProject(e.project_id);
        refreshProjects();
        break;
      case 'task_completed':
        window.clearTimeout(refreshTimer.current);
        refreshTimer.current = window.setTimeout(() => currentIdRef.current && loadProject(currentIdRef.current), 300);
        break;
      case 'run_completed': {
        if (currentIdRef.current === e.project.id) setProject(e.project);
        refreshProjects();
        setFlash(e.run.validation_passed ? 'success' : 'error');
        push(e.run.validation_passed ? 'success' : 'info', e.run.validation_passed ? `${e.project.name} is ready.` : `${e.project.name} finished with issues to review.`);
        const wantSpeech = settings.speakReplies === 'always' || (settings.speakReplies === 'voice' && lastViaRef.current === 'voice');
        if (wantSpeech) speak(e.run.run_id, spokenSummary(e.run));
        break;
      }
      case 'error':
        if (e.code !== 'cancelled') { push('error', e.message); setFlash('error'); }
        if (['api_key_required', 'api_key_invalid', 'auth_failed', 'unauthenticated'].includes(e.code)) refreshAuth();
        refreshProjects();
        if (currentIdRef.current) loadProject(currentIdRef.current);
        break;
    }
  }, [loadProject, refreshProjects, push, settings.speakReplies, speak, refreshAuth]);

  const { run, start, cancel, reset } = useRun(onEvent);
  const running = run.phase === 'connecting' || run.phase === 'running';
  const liveForProject = run.phase !== 'idle' && (run.projectId ?? currentId) === currentId;

  useEffect(() => {
    if (!flash) return;
    const t = window.setTimeout(() => setFlash(null), 4000);
    return () => window.clearTimeout(t);
  }, [flash]);

  // ── Actions ───────────────────────────────────────────────────────────────
  const submit = useCallback((text: string, via: 'text' | 'voice' = 'text') => {
    if (running) return;
    if (serverOnline === false) {
      push('error', 'Chef’s server is not reachable. Start the backend and try again.');
      return;
    }
    lastViaRef.current = via;
    if (via === 'voice') setVoicePrompts((s) => new Set(s).add(text));
    speaker.stop();
    setDraft('');
    setTab('activity');
    setSelectedAgent(null);
    start(text, { projectId: currentId ?? undefined, maxRepairRounds: settings.repairRounds ?? undefined, viaVoice: via === 'voice' });
  }, [running, serverOnline, push, speaker, start, currentId, settings.repairRounds]);

  const micStart = useCallback(() => {
    speaker.stop();
    recorder.start();
  }, [recorder, speaker]);

  const micStop = useCallback(async () => {
    const blob = await recorder.stop();
    if (!blob || blob.size < 1200) {
      push('info', 'That recording was too short. Hold on a moment longer and try again.');
      return;
    }
    setTranscribing(true);
    try {
      const text = await api.transcribe(blob);
      if (settings.autoSendVoice) submit(text, 'voice');
      else {
        setDraft(text);
        setMode('type');
        setVoicePrompts((s) => new Set(s).add(text));
      }
    } catch (e) {
      push('error', (e as Error).message);
    } finally {
      setTranscribing(false);
    }
  }, [recorder, push, settings.autoSendVoice, submit]);

  useEffect(() => {
    if (recorder.error) { push('error', recorder.error); recorder.clearError(); }
  }, [recorder.error]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && recorder.state === 'recording') recorder.cancel();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [recorder]);

  const openProject = useCallback((id: string) => {
    setRailOpen(false);
    if (id === currentId) return;
    if (!running) reset();
    speaker.stop();
    currentIdRef.current = id;
    setCurrentId(id);
    setProject(null);
    setOpenFile(null);
    setSelectedAgent(null);
    setTab('files');
    loadProject(id);
  }, [currentId, running, reset, speaker, loadProject]);

  const requested = params.get('project');
  useEffect(() => {
    if (!requested) return;
    openProject(requested);
    setParams({}, { replace: true });
  }, [requested]); // eslint-disable-line react-hooks/exhaustive-deps

  const newProject = useCallback(() => {
    setRailOpen(false);
    if (!running) reset();
    speaker.stop();
    currentIdRef.current = null;
    setCurrentId(null);
    setProject(null);
    setOpenFile(null);
    setDraft('');
  }, [running, reset, speaker]);

  const deleteProject = useCallback(async (p: ProjectCard) => {
    if (!window.confirm(`Delete “${p.name}” and all of its files? This cannot be undone.`)) return;
    try {
      await api.deleteProject(p.id);
      push('success', `Deleted ${p.name}.`);
      if (p.id === currentId) newProject();
      refreshProjects();
    } catch (e) {
      push('error', (e as Error).message);
    }
  }, [currentId, newProject, refreshProjects, push]);

  const showFile = useCallback((path: string) => {
    setOpenFile(path);
    setTab('files');
    setInspectorOpen(true);
  }, []);

  // ── Core state, derived from real activity only ───────────────────────────
  const voiceState: VoiceState = transcribing ? 'transcribing' : recorder.state === 'error' ? 'idle' : recorder.state;
  const coreMode: CoreMode = voiceState === 'recording' ? 'listening'
    : voiceState === 'transcribing' ? 'transcribing'
      : speaker.speaking ? 'speaking'
        : running ? 'thinking'
          : flash === 'error' ? 'error'
            : flash === 'success' ? 'success'
              : 'idle';
  const coreColor = coreMode === 'thinking' && run.activeAgent ? AGENT_BY_ID[run.activeAgent].color
    : coreMode === 'error' ? '#ff5c7a'
      : coreMode === 'success' ? '#4ade9b'
        : coreMode === 'speaking' ? '#9b6bff'
          : '#3be8ff';
  const audioRef = speaker.speaking ? speaker.analyserRef : recorder.analyserRef;
  const reduced = settings.effects === 'reduced';

  const core = (onActivate?: () => void) => (
    <Suspense fallback={<div className="h-full w-full" />}>
      <CoreScene mode={coreMode} color={coreColor} analyserRef={audioRef} reduced={reduced}
        onActivate={onActivate} activateLabel={onActivate ? 'Start speaking your request' : undefined} />
    </Suspense>
  );

  const composer = (
    <Composer
      draft={draft} onDraft={setDraft} onSubmit={(t) => submit(t, 'text')}
      running={running} stopping={run.stopping} onCancelRun={cancel}
      mode={mode} onMode={setMode}
      voiceState={voiceState} elapsed={recorder.elapsed} maxSeconds={recorder.maxSeconds}
      analyserRef={recorder.analyserRef}
      onMicStart={micStart} onMicStop={micStop} onMicCancel={recorder.cancel}
      placeholder={currentId ? 'Ask for a change, e.g. “add dark mode and persist it”' : 'Describe the software you want to build…'}
      autoFocus
    />
  );

  const view = currentId || run.phase !== 'idle' ? 'workspace' : 'home';
  const { done, total } = taskProgress(run);
  const lastRun = project?.runs.at(-1);
  const statusMeta = running ? STATUS_META.running : lastRun ? STATUS_META[lastRun.status] : null;
  const title = (project?.plan ? project.name : null) ?? (liveForProject ? run.plan?.name : null) ?? project?.name ?? 'New project';

  const inspectorPanel = (
    <Inspector tab={tab} onTab={setTab} run={run} liveForProject={liveForProject} project={project}
      selectedAgent={selectedAgent} onClearAgent={() => setSelectedAgent(null)}
      openFile={openFile} onOpenFile={setOpenFile} onToast={push} canReveal={isAdmin && config?.environment !== 'production'} />
  );

  return (
    <div className="ambient flex h-full">
      <div className="grid-floor pointer-events-none fixed inset-0" />

      {/* Rail: static on large screens, drawer on small ones */}
      <aside className="glass-quiet relative z-20 hidden w-[264px] shrink-0 border-y-0 border-l-0 lg:block">
        <Rail projects={projects} currentId={currentId} loading={projectsLoading} onOpen={openProject} onNew={newProject}
          onDelete={deleteProject} onSettings={() => setSettingsOpen(true)} serverOnline={serverOnline} openaiReady={keyReady} account={me ? { name: me.user.full_name, email: me.user.email, isAdmin, onLogout: async () => { await logout(); navigate('/login'); } } : undefined} />
      </aside>
      <AnimatePresence>
        {railOpen && (
          <>
            <motion.div className="fixed inset-0 z-30 bg-black/60 lg:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setRailOpen(false)} />
            <motion.aside className="glass fixed inset-y-0 left-0 z-40 w-[min(284px,86vw)] pb-[env(safe-area-inset-bottom)] lg:hidden" initial={{ x: '-100%' }} animate={{ x: 0 }} exit={{ x: '-100%' }} transition={{ type: 'spring', damping: 30, stiffness: 300 }}>
              <Rail projects={projects} currentId={currentId} loading={projectsLoading} onOpen={openProject} onNew={newProject}
                onDelete={deleteProject} onSettings={() => { setRailOpen(false); setSettingsOpen(true); }} serverOnline={serverOnline} openaiReady={keyReady} account={me ? { name: me.user.full_name, email: me.user.email, isAdmin, onLogout: async () => { await logout(); navigate('/login'); } } : undefined} />
            </motion.aside>
          </>
        )}
      </AnimatePresence>

      <main className="relative z-10 flex min-w-0 flex-1 flex-col">
        {/* Top bar */}
        <header className="flex h-14 shrink-0 items-center gap-3 px-4 sm:px-6">
          <button onClick={() => setRailOpen(true)} className="rounded-lg p-2 text-haze hover:text-signal lg:hidden" aria-label="Open projects"><Menu size={19} /></button>
          {view === 'workspace' ? (
            <div className="flex min-w-0 items-center gap-2 text-sm">
              <button onClick={newProject} className="hidden text-haze hover:text-signal sm:inline">Projects</button>
              <ChevronRight size={14} className="hidden text-dim sm:inline" />
              <h1 className="truncate font-semibold tracking-tight text-signal">{title}</h1>
              {statusMeta && (
                <span className="ml-1 flex shrink-0 items-center gap-1.5 rounded-full border border-line px-2.5 py-0.5 text-xs" style={{ color: statusMeta.color }}>
                  <span className={`h-1.5 w-1.5 rounded-full ${running ? 'animate-pulse' : ''}`} style={{ background: statusMeta.color }} />
                  {running && total ? `${done}/${total} tasks` : statusMeta.label}
                </span>
              )}
            </div>
          ) : (
            <div className="flex items-center gap-2 lg:hidden"><ChefMark size={24} /><span className="font-semibold">Chef</span></div>
          )}
          {view === 'workspace' && (
            <button onClick={() => setInspectorOpen(true)} className="btn-ghost ml-auto flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs xl:hidden">
              <PanelRight size={15} /> Details
            </button>
          )}
        </header>

        {serverOnline === false && (
          <div className="mx-4 mb-2 flex items-start gap-3 rounded-xl border border-rose/30 bg-rose/[0.07] px-4 py-2.5 text-sm sm:mx-6">
            <AlertTriangle size={16} className="mt-0.5 shrink-0 text-rose" />
            <p className="text-signal">Can’t reach Chef’s server. Check your connection, then <button className="underline" onClick={() => { refreshProjects(); api.config().then(setConfig).catch(() => undefined); }}>retry</button>.</p>
          </div>
        )}

        {view === 'home' ? (
          <div className="flex min-h-0 flex-1 flex-col items-center overflow-y-auto px-4 pb-8 sm:px-6">
            <div className="relative h-[clamp(150px,30dvh,420px)] w-full max-w-[560px] shrink-0 sm:h-[clamp(200px,38dvh,460px)] short:h-[110px] typing:hidden">
              {core(running || voiceState !== 'idle' ? undefined : micStart)}
            </div>
            <div className="w-full max-w-[720px]">
              <h1 className="text-center text-[clamp(1.75rem,4.6vw,3.1rem)] short:text-[1.6rem] leading-[1.08] font-semibold tracking-[-0.035em] text-balance">
                Describe the software.<br />Four agents build it.
              </h1>
              <p className="mx-auto mt-4 max-w-[54ch] text-center text-[15px] text-haze short:hidden">
                Chef plans, architects, writes and checks a complete project, then keeps refining it as you ask for changes by text or by voice.
                Tap the core to talk.
              </p>
              <div className="mt-8 short:mt-4">{composer}</div>
              <div className="mt-4 flex flex-wrap justify-center gap-2">
                {EXAMPLES.map((ex) => (
                  <button key={ex} onClick={() => { setDraft(ex); setMode('type'); }}
                    className="rounded-full border border-line bg-white/[0.015] px-3.5 py-1.5 text-left text-[13px] text-haze transition-colors hover:border-ion/35 hover:text-signal">
                    {ex}
                  </button>
                ))}
              </div>
              <ol className="mt-12 grid grid-cols-2 gap-x-6 gap-y-5 sm:grid-cols-4" aria-label="How Chef works">
                {AGENTS.map((a, i) => (
                  <li key={a.id} className="relative">
                    <div className="flex items-center gap-2">
                      <span className="h-2 w-2 rounded-full" style={{ background: a.color, boxShadow: `0 0 10px ${a.color}` }} />
                      <span className="text-sm font-medium">{a.name}</span>
                      {i < AGENTS.length - 1 && <span className="ml-auto hidden h-px flex-1 bg-gradient-to-r from-line to-transparent sm:block" />}
                    </div>
                    <p className="mt-1.5 text-xs leading-relaxed text-haze">{a.role}</p>
                  </li>
                ))}
              </ol>
            </div>
          </div>
        ) : (
          <div className="flex min-h-0 flex-1">
            {/* Stage */}
            <div className="flex min-w-0 flex-1 flex-col">
              <div className="min-h-0 flex-1 overflow-y-auto px-4 sm:px-6">
                <div className="relative mx-auto h-[clamp(240px,44dvh,460px)] w-full max-w-4xl short:h-[180px] typing:hidden">
                  <AgentNetwork agents={liveForProject ? run.agents : idleAgents} activeAgent={liveForProject ? run.activeAgent : null}
                    handoffs={liveForProject ? run.handoffs : []} selected={selectedAgent}
                    onSelect={(id) => { setSelectedAgent((s) => (s === id ? null : id)); setTab('activity'); setInspectorOpen(true); }}>
                    {core()}
                  </AgentNetwork>
                </div>
                <Thread project={project} run={run} liveForProject={liveForProject} voicePrompts={voicePrompts}
                  speakingId={speakingId} speechLoading={speaker.loading} onSpeak={speak}
                  onStopSpeaking={speaker.stop} onOpenFile={showFile} />
              </div>
              <div className="shrink-0 px-4 pt-2 pb-[max(1rem,env(safe-area-inset-bottom))] sm:px-6">
                <div className="mx-auto max-w-3xl">{composer}</div>
              </div>
            </div>

            {/* Inspector: docked on xl, sheet below that */}
            <aside className="glass-quiet hidden w-[420px] shrink-0 border-y-0 border-r-0 xl:block">
              {inspectorPanel}
            </aside>
            <AnimatePresence>
              {inspectorOpen && (
                <>
                  <motion.div className="fixed inset-0 z-30 bg-black/60 xl:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setInspectorOpen(false)} />
                  <motion.aside className="glass fixed inset-y-0 right-0 z-40 flex w-[min(460px,100vw)] flex-col pb-[env(safe-area-inset-bottom)] xl:hidden"
                    initial={{ x: '100%' }} animate={{ x: 0 }} exit={{ x: '100%' }} transition={{ type: 'spring', damping: 32, stiffness: 320 }}>
                    <div className="flex justify-end px-3 pt-3">
                      <button onClick={() => setInspectorOpen(false)} className="rounded-full p-2 text-haze hover:text-signal" aria-label="Close details"><X size={18} /></button>
                    </div>
                    <div className="min-h-0 flex-1">{inspectorPanel}</div>
                  </motion.aside>
                </>
              )}
            </AnimatePresence>
          </div>
        )}
      </main>

      <SettingsSheet open={settingsOpen} onClose={() => setSettingsOpen(false)} settings={settings} update={update} config={config}
        onPreviewVoice={() => speak('preview', 'Hi, I am Chef. Your project plan is ready and the agents are standing by.')}
        keyStatus={isAdmin ? { label: 'Platform key', ok: true } : me?.api_key.configured ? { label: `Your key (sk-${me.api_key.hint}) · ${me.api_key.status}`, ok: me.api_key.status !== 'invalid' } : { label: 'Not set', ok: false }} />
      <Toasts toasts={toasts} onDismiss={dismiss} />
    </div>
  );

}

const idleAgents = Object.fromEntries(
  AGENTS.map((a) => [a.id, { status: 'idle', activity: '', calls: 0, tokens: 0, retries: 0, busyMs: 0 }]),
) as ReturnType<typeof useRun>['run']['agents'];

