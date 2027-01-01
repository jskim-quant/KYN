'use client';
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { createClient } from '@/lib/supabase';
import type { Analysis, Family, PlanRow } from '@/lib/succession/types';
import { getDemo, getSnapshot, runAnalysis, type RunOptions } from '@/lib/succession/api';
import { chosen, firstStop } from '@/lib/succession/frontier';
import { familyKey, issues, type Issue } from '@/lib/planner/family';
import { toSelection } from '@/lib/planner/select';
import { loadPlanner, saveState, saveTables } from '@/lib/planner/store';
import type { Saved, Selection, Snapshot } from '@/lib/planner/types';

interface Done { job: string; result: Analysis; key: string; opt: string }
interface Planner {
  base: '/dashboard' | '/demo'; demo: boolean; loading: boolean; familyName: string; rename: (name: string) => Promise<boolean>; hasFamily: boolean; familyId: string;
  family: Family | null; edit: (f: Family) => void; key: string; problems: Issue[];
  dirty: boolean; saving: boolean; save: () => Promise<boolean>; where: 'account' | 'device' | 'none'; notes: string[]; clearNotes: () => void;
  error: string; setError: (e: string) => void;
  snapshot: Snapshot | null; snapshotError: string;
  expert: boolean; setExpert: (x: boolean) => void;
  opt: RunOptions; setOpt: (o: RunOptions) => void; run: () => Promise<void>; stop: () => void; stage: string;
  done: Done | null; fresh: boolean; planId: string; look: (id: string) => void;
  selection: Selection | null; choose: (p: PlanRow) => Promise<void>; progress: (key: string, p: { done?: boolean; date?: string }) => void; drop: () => void;
  loadDemo: (which: string) => Promise<void>; restore: (x: Saved) => void; settle: () => Promise<boolean>;
}
const Ctx = createContext<Planner | null>(null);
export const usePlanner = () => { const x = useContext(Ctx); if (!x) throw new Error('PlannerProvider가 필요해요'); return x; };
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function PlannerProvider({ demo = false, children }: { demo?: boolean; children: React.ReactNode }) {
  const db = useMemo(() => (demo ? null : createClient()), [demo]);
  const [loading, setLoading] = useState(true);
  const [fid, setFid] = useState('');
  const [familyName, setFamilyName] = useState('');
  const [family, setFamily] = useState<Family | null>(null);
  const stored = useRef<Family | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [where, setWhere] = useState<Planner['where']>('none');
  const [notes, setNotes] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [snapshotError, setSnapshotError] = useState('');
  const [opt, setOpt] = useState<RunOptions>({ depth: 'standard', law_mode: 'promulgated', tax_tolerance: 0.05 });
  const [expert, showExpert] = useState(true);
  useEffect(() => { try { showExpert(localStorage.getItem('kyn_simple') !== '1'); } catch { /* 저장소를 못 쓰는 브라우저 */ } }, []);
  const setExpert = (x: boolean) => { showExpert(x); try { localStorage.setItem('kyn_simple', x ? '0' : '1'); } catch { /* 이번에만 적용한다 */ } };
  const [stage, setStage] = useState('');
  const [done, setDone] = useState<Done | null>(null);
  const [planId, look] = useState('');
  const [selection, setSelection] = useState<Selection | null>(null);
  const queue = useRef<Promise<void>>(Promise.resolve());
  const abort = useRef<AbortController | null>(null);
  const imported = useRef(false); // 백업에서 불러오고 아직 저장하지 않았다

  const key = useMemo(() => (family ? familyKey(family) : ''), [family]);
  const problems = useMemo(() => (family ? issues(family) : []), [family]);
  const blocked = problems.some((p) => p.level === 'block');

  const loadDemo = useCallback(async (which: string) => {
    setError(''); abort.current?.abort(); setStage('');
    try { setFamily(await getDemo(which)); setDone(null); setSelection(null); setDirty(false); } catch (e) { setError(msg(e)); }
  }, []);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        if (!db) { await loadDemo('base'); return; }
        const x = await loadPlanner(db);
        if (!live || !x) return;
        setFid(x.familyId); setFamilyName(x.familyName); const named = { ...x.family, name: x.familyName }; setFamily(named); stored.current = named;
        setSelection(x.selection); setNotes(x.notes); setWhere(x.where);
      } catch (e) { if (live) setError(msg(e)); } finally { if (live) setLoading(false); }
    })();
    return () => { live = false; abort.current?.abort(); };
  }, [db, loadDemo]);

  // 현황 숫자: 입력이 멈추고 잠시 뒤에 다시 계산한다
  useEffect(() => {
    if (!family || blocked) { setSnapshot(null); return; }
    let live = true;
    const t = setTimeout(() => {
      getSnapshot(family).then((x) => { if (live) { setSnapshot(x); setSnapshotError(''); } }).catch((e) => { if (live) { setSnapshot(null); setSnapshotError(msg(e)); } });
    }, 400);
    return () => { live = false; clearTimeout(t); };
  }, [family, blocked]);

  useEffect(() => {
    if (!dirty || demo) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty, demo]);

  const edit = (f: Family) => { setFamily(f); setDirty(true); };

  /** 가족 이름은 따로 저장 단추 없이 바로 저장한다. 계산에는 쓰지 않는다. */
  async function rename(name: string): Promise<boolean> {
    const next = name.trim();
    if (!next) return false;
    if (db && fid) {
      // 권한이 없으면 오류 없이 0줄이 바뀌므로 바뀐 줄을 확인한다
      const { data, error: e } = await db.from('families').update({ name: next, updated_at: new Date().toISOString() }).eq('id', fid).select('id');
      if (e || !data?.length) { setError('가족 이름을 저장하지 못했어요. 연결을 확인하고 다시 시도해 주세요.'); return false; }
    }
    setError(''); setFamilyName(next); setFamily((f) => (f ? { ...f, name: next } : f));
    if (stored.current) stored.current = { ...stored.current, name: next };
    return true;
  }

  async function save(): Promise<boolean> {
    if (!family) return false;
    if (!db || !fid) { setDirty(false); return true; }
    setSaving(true); setError('');
    try {
      await saveTables(db, fid, family, stored.current ?? family);
      setWhere(await saveState(db, fid, { family, selection }));
      stored.current = family; imported.current = false; setDirty(false); setNotes([]);
      return true;
    } catch (e) { setError(msg(e)); return false; } finally { setSaving(false); }
  }
  async function keep(s: Selection | null) {
    setSelection(s);
    if (!db || !fid) return;
    // 빠르게 여러 번 눌러도 마지막 상태가 남도록 차례로 저장한다
    queue.current = queue.current.then(async () => {
      try { setWhere(await saveState(db, fid, { family: stored.current ?? family, selection: s })); } catch (e) { setError(msg(e)); }
    });
    await queue.current;
  }

  async function run() {
    if (!family || blocked) return;
    abort.current?.abort();
    const ctl = (abort.current = new AbortController());
    setError(''); setStage('준비');
    if (dirty && !(await save())) { setStage(''); return; }
    try {
      const out = await runAnalysis(family, opt, setStage, ctl.signal);
      setDone({ ...out, key, opt: JSON.stringify(opt) });
      const fr = out.result.frontier, stop = fr && firstStop(fr, 'tax');
      look((fr && (stop == null ? out.result.benchmark_id : chosen(fr, 'tax', stop))) || (out.result.recommendations.find((x) => x.slot === 'balanced')?.plan_id ?? out.result.benchmark_id));
    } catch (e) { if (!ctl.signal.aborted) setError(msg(e)); } finally { if (!ctl.signal.aborted) setStage(''); }
  }
  const stop = () => { abort.current?.abort(); setStage(''); };
  async function choose(p: PlanRow) {
    if (!done) return;
    await keep(toSelection(done.result, done.key, p, selection));
  }
  const value: Planner = {
    base: demo ? '/demo' : '/dashboard', demo, loading, familyName: demo ? family?.name ?? '' : familyName, rename, hasFamily: demo || !!fid, familyId: fid,
    family, edit, key, problems, dirty: dirty && !demo, saving, save, where, notes, clearNotes: () => setNotes([]), error, setError,
    snapshot, snapshotError, expert, setExpert, opt, setOpt, run, stop, stage, done, fresh: !!done && done.key === key && done.opt === JSON.stringify(opt), planId, look, selection, choose,
    progress: (k, p) => { if (selection) void keep({ ...selection, progress: { ...selection.progress, [k]: { ...selection.progress[k], ...p } } }); },
    drop: () => void keep(null), loadDemo,
    restore: (x) => { if (!x.family) return; stop(); imported.current = true; setDone(null); setSelection(x.selection); edit({ ...x.family, name: familyName || x.family.name }); },
    // 자리를 비워 로그아웃할 때. 직접 고친 내용은 저장하고, 확인하지 않은 백업은 저장된 자료를 덮지 않게 버린다
    settle: async () => { if (!imported.current) return save(); setDirty(false); return true; },
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
