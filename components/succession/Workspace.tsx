'use client';
import { useEffect, useRef, useState } from 'react';
import type { Analysis, Family } from '@/lib/succession/types';
import { getDemo, reportUrl, runAnalysis, type RunOptions } from '@/lib/succession/api';
import FamilyEditor from './FamilyEditor';
import { Compare, Corporate, Evidence, Structure, Summary, Timing } from './Results';
import s from './succession.module.css';

const TABS = [['input', '가족·자산'], ['summary', '결론'], ['compare', '전략 비교'], ['structure', '거래·소유권'], ['timing', '최적 시점'], ['corp', '가족법인'], ['evidence', '근거·한계']] as const;
type Tab = (typeof TABS)[number][0];

export default function Workspace({ load }: { load?: () => Promise<{ family: Family; notes: string[] } | null> }) {
  const [family, setFamily] = useState<Family | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  const [tab, setTab] = useState<Tab>('input');
  const [opt, setOpt] = useState<RunOptions>({ depth: 'standard', law_mode: 'promulgated', tax_tolerance: 0.05 });
  const [stage, setStage] = useState('');
  const [error, setError] = useState('');
  const [done, setDone] = useState<{ job: string; result: Analysis } | null>(null);
  const [plan, setPlan] = useState('');
  const abort = useRef<AbortController | null>(null);

  async function demo(growth: string) {
    setError('');
    try { setFamily(await getDemo(growth)); setNotes([]); setDone(null); setTab('input'); } catch (e) { setError(msg(e)); }
  }
  useEffect(() => {
    (async () => {
      try {
        const own = load ? await load() : null;
        if (own && own.family.members.length) { setFamily(own.family); setNotes(own.notes); return; }
      } catch (e) { setError(msg(e)); }
      await demo('base');
    })();
    return () => abort.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function run() {
    if (!family) return;
    abort.current?.abort();
    const ctl = (abort.current = new AbortController());
    setError(''); setStage('대기');
    try {
      const out = await runAnalysis(family, opt, setStage, ctl.signal);
      setDone(out);
      setPlan(out.result.recommendations.find((x) => x.slot === 'balanced')?.plan_id ?? out.result.benchmark_id);
      setTab('summary');
      window.scrollTo({ top: 0 });
    } catch (e) { if (!ctl.signal.aborted) setError(msg(e)); } finally { if (!ctl.signal.aborted) setStage(''); }
  }
  function save() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(family, null, 2)], { type: 'application/json' }));
    Object.assign(document.createElement('a'), { href: url, download: 'kyn-family.json' }).click();
    URL.revokeObjectURL(url);
  }
  async function open(file?: File) {
    if (!file) return;
    try {
      const f = JSON.parse(await file.text());
      if (!Array.isArray(f.members) || !Array.isArray(f.assets) || !f.assumptions) throw new Error('KYN 가족 파일이 아닙니다');
      setFamily(f); setNotes([]); setDone(null); setError('');
    } catch (e) { setError(`파일을 열지 못했습니다: ${msg(e)}`); }
  }

  const r = done?.result;
  const row = r?.plans.find((p) => p.id === plan && p.status !== 'rejected') ?? r?.plans.find((p) => p.id === r.benchmark_id);
  return (
    <div className={s.root}>
      <h1>가족 자산승계 엔진</h1>
      <p className={s.lead}>누구에게, 언제, 어떤 방식으로 넘기는 것이 나은지 계산합니다. 그대로 보유하는 경우를 늘 비교 기준으로 둡니다.</p>
      {family?.synthetic && <p className={s.note} style={{ marginTop: 8 }}>지금 보이는 가족은 합성 데이터입니다.</p>}
      <div className={s.tabs} role="tablist">
        {TABS.map(([k, label]) => <button key={k} role="tab" aria-selected={tab === k} disabled={k !== 'input' && k !== 'corp' && !r} onClick={() => setTab(k)}>{label}</button>)}
      </div>
      {error && <div className={s.alert} role="alert">{error}</div>}

      {tab === 'input' && family && (<>
        <div className={s.bar}>
          <label className={s.field}>탐색 깊이
            <select value={opt.depth} onChange={(e) => setOpt({ ...opt, depth: e.target.value as RunOptions['depth'] })}><option value="standard">표준 (1분 안팎)</option><option value="quick">빠르게</option></select></label>
          <label className={s.field}>미래 세법
            <select value={opt.law_mode} onChange={(e) => setOpt({ ...opt, law_mode: e.target.value as RunOptions['law_mode'] })}><option value="promulgated">공포된 개정 반영</option><option value="current">현행법 유지</option></select></label>
          <button className={s.primary} onClick={run} disabled={!!stage}>{stage ? `${stage}…` : '전략 분석'}</button>
        </div>
        {notes.length > 0 && <div className={s.caution}><b>기존 데이터에서 채운 가정</b><ul className={s.list}>{notes.map((n) => <li key={n}>{n}</li>)}</ul></div>}
        <FamilyEditor family={family} onChange={(f) => { setFamily(f); setDone(null); }} />
        <section className={s.section}>
          <h2>불러오기와 저장</h2>
          <p className={s.note}>입력값은 서버에 저장하지 않습니다. 계산 결과는 서버 메모리에 최대 1시간 남습니다.</p>
          <div className={s.bar}>
            <button className={s.plain} onClick={save}>파일로 저장</button>
            <label className={s.field}>파일 열기<input type="file" accept="application/json" onChange={(e) => open(e.target.files?.[0])} style={{ paddingTop: 8 }} /></label>
            <label className={s.field}>합성 사례 불러오기
              <select value="" onChange={(e) => demo(e.target.value)}><option value="" disabled>사례 선택</option><option value="base">토지·상가 가족 (연 5% 상승)</option><option value="conservative">토지·상가 가족 (연 3%)</option><option value="aggressive">토지·상가 가족 (연 8%)</option><option value="corporate">법인 두 개를 가진 가족</option></select></label>
          </div>
        </section>
      </>)}
      {!family && !error && <p style={{ marginTop: 24 }}>불러오는 중입니다.</p>}
      {r && row && tab !== 'input' && tab !== 'corp' && (<>
        {tab === 'summary' && <Summary r={r} plan={row} onPick={setPlan} />}
        {tab === 'compare' && <Compare r={r} plan={row} onPick={(id) => { setPlan(id); setTab('summary'); }} />}
        {tab === 'structure' && <Structure r={r} plan={row} />}
        {tab === 'timing' && <Timing r={r} />}
        {tab === 'evidence' && <Evidence r={r} />}
        {tab === 'summary' && done && <div className={s.bar}><a className={s.plain} style={{ display: 'inline-flex', alignItems: 'center' }} href={reportUrl(done.job)} download>PDF 보고서 받기</a></div>}
        <p className={s.note} style={{ marginTop: 32 }}>계산 참고자료이며 세무·법률·투자 자문이 아닙니다. 실행 전 세무사 검토를 받으세요.</p>
      </>)}
      {tab === 'corp' && <Corporate />}
    </div>
  );
}
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));
