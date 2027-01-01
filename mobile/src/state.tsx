import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import type { Analysis, Family, PlanRow } from '@/lib/succession/types';
import { getDemo, getSnapshot, runAnalysis, server } from '@/lib/succession/api';
import { familyKey, issues } from '@/lib/planner/family';
import { toSelection } from '@/lib/planner/select';
import { loadPlanner, saveState, saveTables } from '@/lib/planner/store';
import type { Selection, Snapshot } from '@/lib/planner/types';
import { accountStore, DemoStore, type Store } from '@/lib/planner/workspace';
import { db, HOME } from './session';

server.base = HOME;
server.token = async () => (db ? (await db.auth.getSession()).data.session?.access_token ?? null : null);
const msg = (e: unknown) => (e instanceof TypeError ? '화면 서버에 연결하지 못했어요. 더보기에서 주소를 확인해 주세요.' : e instanceof Error ? e.message : String(e));

interface State {
  who: 'loading' | 'demo' | 'user'; email: string; name: string; family: Family | null; snapshot: Snapshot | null; error: string; clear: () => void;
  dirty: boolean; edit: (f: Family) => void; save: () => Promise<void>; saving: boolean; blocks: string[];
  stage: string; run: () => Promise<void>; stop: () => void; done: { job: string; result: Analysis } | null; fresh: boolean;
  selection: Selection | null; stale: boolean; choose: (p: PlanRow) => Promise<void>; mark: (key: string, done: boolean) => Promise<void>; reviews: Store | null;
  login: (email: string, password: string) => Promise<boolean>; logout: () => Promise<void>; reload: () => Promise<void>;
}
const Ctx = createContext<State | null>(null);
export const useKyn = () => useContext(Ctx)!;

export function Provider({ children }: { children: React.ReactNode }) {
  const [who, setWho] = useState<State['who']>('loading');
  const [email, setEmail] = useState(''), [name, setName] = useState(''), [fid, setFid] = useState('');
  const [family, setFamily] = useState<Family | null>(null), [selection, setSelection] = useState<Selection | null>(null), [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState(''), [dirty, setDirty] = useState(false), [saving, setSaving] = useState(false), [stage, setStage] = useState('');
  const [done, setDone] = useState<{ job: string; result: Analysis; key: string } | null>(null);
  const stored = useRef<Family | null>(null), abort = useRef<AbortController | null>(null);
  const key = useMemo(() => (family ? familyKey(family) : ''), [family]);
  const blocks = useMemo(() => (family ? issues(family).filter((x) => x.level === 'block').map((x) => x.text) : []), [family]);

  const load = useCallback(async () => {
    setError(''); abort.current?.abort(); setStage(''); setDone(null); setDirty(false);
    try {
      const user = db ? (await db.auth.getSession()).data.session?.user : null;
      if (!db || !user) { setWho('demo'); setEmail(''); setFid(''); setSelection(null); const f = await getDemo('base'); setFamily(f); setName(f.name); return; }
      setWho('user'); setEmail(user.email ?? '');
      const x = await loadPlanner(db);
      if (!x) { setFamily(null); setError('연결된 가족이 없어요. 웹에서 가족을 먼저 만들어 주세요.'); return; }
      const f = { ...x.family, name: x.familyName };
      stored.current = f; setFamily(f); setFid(x.familyId); setName(x.familyName); setSelection(x.selection);
    } catch (e) { setError(msg(e)); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!family || blocks.length) { setSnapshot(null); return; }
    let live = true;
    const t = setTimeout(() => getSnapshot(family).then((x) => live && setSnapshot(x)).catch((e) => live && setError(msg(e))), 400);
    return () => { live = false; clearTimeout(t); };
  }, [family, blocks.length]);

  async function save() {
    if (!family) return;
    if (!db || !fid) { setDirty(false); return; }
    setSaving(true); setError('');
    try { await saveTables(db, fid, family, stored.current ?? family); await saveState(db, fid, { family, selection }); stored.current = family; setDirty(false); }
    catch (e) { setError(msg(e)); throw e; } finally { setSaving(false); }
  }
  async function keep(s: Selection) { setSelection(s); if (db && fid) try { await saveState(db, fid, { family: stored.current ?? family, selection: s }); } catch (e) { setError(msg(e)); } }
  async function run() {
    if (!family || blocks.length) return;
    const ctl = (abort.current = new AbortController());
    setError(''); setStage('준비');
    try { if (dirty) await save(); const out = await runAnalysis(family, { depth: 'standard', law_mode: 'promulgated', tax_tolerance: 0.05 }, setStage, ctl.signal); setDone({ ...out, key }); }
    catch (e) { if (!ctl.signal.aborted) setError(msg(e)); } finally { if (abort.current === ctl) setStage(''); }
  }
  const reviews = useMemo(() => (who === 'demo' ? new DemoStore() : db && fid ? accountStore(db, fid) : null), [who, fid]);
  const value: State = {
    who, email, name, family, snapshot, error, clear: () => setError(''), dirty: dirty && who === 'user', edit: (f) => { setFamily(f); setDirty(true); }, save: () => save().catch(() => undefined), saving, blocks,
    stage, run, stop: () => { abort.current?.abort(); setStage(''); }, done, fresh: done?.key === key, selection, stale: !!selection && selection.family_key !== key,
    choose: (p) => keep(toSelection(done!.result, done!.key, p, selection)), mark: async (k, x) => { if (selection) await keep({ ...selection, progress: { ...selection.progress, [k]: { ...selection.progress[k], done: x } } }); }, reviews, reload: load,
    login: async (e, p) => { if (!db) return false; const { error: x } = await db.auth.signInWithPassword({ email: e.trim(), password: p }); if (x) { setError('이메일이나 비밀번호가 맞지 않아요.'); return false; } await load(); return true; },
    logout: async () => { await db?.auth.signOut(); await load(); },
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
