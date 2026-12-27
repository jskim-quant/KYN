'use client';
import { useEffect, useRef, useState } from 'react';
import type { Analysis, PlanRow, PrecisionResult, PrecisionSide } from '@/lib/succession/types';
import { runPrecision } from '@/lib/succession/api';
import { eok, pct, signed } from '@/lib/succession/format';
import { won } from '@/lib/succession/tone';
import { Lines } from './Model';
import Table from './Table';
import s from './succession.module.css';

const SIZES: [number, string][] = [[20_000, '2만 가지 (15초쯤)'], [100_000, '10만 가지 (1분쯤)'], [500_000, '50만 가지 (3분 넘게)']];
const ROWS: [keyof PrecisionSide['quantiles'], string][] = [['p5', '운이 나쁜 5%'], ['p25', '운이 나쁜 25%'], ['p50', '가운데'], ['p75', '운이 좋은 25%'], ['p95', '운이 좋은 5%'], ['es95', '가장 나쁜 5%의 평균 손실 (CVaR 95%)']];
const count = (v: number) => (v < 10_000 ? v.toLocaleString() : `${+(v / 10_000).toFixed(1)}만`);
const SOURCE = '#A97C1E';

/** 고른 방법 하나를 훨씬 많은 미래로 다시 계산한다 */
export default function Precision({ r, plan }: { r: Analysis; plan: PlanRow }) {
  const [paths, setPaths] = useState(100_000);
  const [x, setX] = useState<PrecisionResult | null>(null);
  const [stage, setStage] = useState('');
  const [err, setErr] = useState('');
  const ctl = useRef<AbortController | null>(null);
  useEffect(() => { setX(null); setErr(''); setStage(''); return () => ctl.current?.abort(); }, [plan.id, r]);
  if (!plan.plan) return null;
  async function run() {
    const c = (ctl.current = new AbortController());
    setErr(''); setStage('계산 준비');
    try { setX(await runPrecision({ family: r.family, plan: plan.plan, paths, seed: r.meta.seed, law_mode: r.meta.law_mode === 'current' ? 'current' : 'promulgated' }, setStage, c.signal)); }
    catch (e) { if (!c.signal.aborted) setErr(e instanceof Error ? e.message : String(e)); }
    finally { if (!c.signal.aborted) setStage(''); }
  }
  const cell = (side: PrecisionSide, k: keyof PrecisionSide['quantiles']) => { const q = side.quantiles[k]; return <>{k === 'es95' && q.value <= 0 ? '손실 없음' : eok(q.value)}<br /><span className={s.note}>{eok(q.lo)}~{eok(q.hi)}</span></>; };
  const d = x?.difference;
  const sure = d && Math.abs(d.wealth.mean) > 1.96 * d.wealth.se;
  const g = x && (x.gains.difference ?? x.gains.wealth);
  return (
    <section className={s.section}>
      <h2>더 많은 미래로 다시 확인하기</h2>
      <p className={s.note}>지금 결과는 {r.meta.paths.toLocaleString()}가지로 계산했어요. 이 방법 하나만 골라 훨씬 많은 미래로 다시 계산해요.</p>
      <div className={s.bar}>
        <label className={s.field}>미래 수<select value={paths} disabled={!!stage} onChange={(e) => setPaths(Number(e.target.value))}>{SIZES.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></label>
        <button type="button" className={s.primary} disabled={!!stage} onClick={run}>{stage ? '계산하고 있어요' : '다시 확인하기'}</button>
      </div>
      {stage && <p className={s.note} role="status" style={{ marginTop: 8 }}>{stage} 중이에요.</p>}
      {err && <div className={s.alert}>{err}</div>}
      {x && <>
        <p className={s.answer}>{d ? (sure ? `순자산 차이는 평균 ${signed(d.wealth.mean)}이고, 계산 오차는 ±${won(1.96 * d.wealth.se)}이에요.` : `순자산 차이가 계산 오차보다 작아서 어느 쪽이 나은지 말할 수 없어요.`) : `마지막 순자산은 평균 ${eok(x.hold.wealth.mean)}이고, 계산 오차는 ±${won(1.96 * x.hold.wealth.se)}이에요.`}</p>
        {d && <p className={s.note}>{x.paths.toLocaleString()}가지 중 {pct(d.p_better)}에서 이 방법이 나았어요. 세금 차이는 {signed(d.tax.mean)}이고 계산 오차는 ±{won(1.96 * d.tax.se)}이에요. 오차는 난수 때문에 생기는 것만 뜻하고, 상승률 같은 가정이 틀릴 가능성은 아니에요.</p>}
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}>
          <thead><tr><th>마지막 순자산</th><th>그대로 두면</th>{d && <th>이 방법</th>}</tr></thead>
          <tbody>
            {ROWS.map(([k, t]) => <tr key={k}><td>{t}</td><td>{cell(x.hold, k)}</td>{d && <td>{cell(x.plan, k)}</td>}</tr>)}
            <tr><td>대출이나 급매가 필요할 확률</td><td>{pct(x.hold.p_shortfall)}</td>{d && <td>{pct(x.plan.p_shortfall)}</td>}</tr>
            <tr><td>부동산을 급히 팔 확률</td><td>{pct(x.hold.p_forced_sale)}</td>{d && <td>{pct(x.plan.p_forced_sale)}</td>}</tr>
            <tr><td>모자란 돈 (가장 나쁜 1%)</td><td>{eok(x.hold.max_gap_p99)}</td>{d && <td>{eok(x.plan.max_gap_p99)}</td>}</tr>
          </tbody></Table>
        <p className={s.note}>작은 글씨는 95% 신뢰구간이에요. 분위수의 구간은 결과를 200번 다시 뽑아(bootstrap) 구했어요.</p>

        <h3 style={{ marginTop: 28 }}>무엇 때문에 결과가 달라지나요?</h3>
        <p className={s.note}>하나씩 고정했을 때 결과의 폭(90% 구간)이 얼마나 좁아지는지예요. 서로 겹쳐서 합이 100%는 아니에요.</p>
        <div className={s.shares}>{x.sources.slice(1).map((q) => { const v = Math.max(0, q.removed); return <div key={q.source}><span>{q.source}</span><i><b style={{ width: `${v * 100}%`, background: SOURCE }} /></i><em>{v < 0.005 ? '거의 없음' : pct(v)}</em></div>; })}</div>

        {x.convergence.length > 2 && <>
          <h3 style={{ marginTop: 28 }}>미래 수를 늘려도 결론이 같나요?</h3>
          <Lines years={x.convergence.map((c) => c.paths)} at={count} fmt={(v) => eok(v)} label="정밀 계산 수렴" band={{ lo: x.convergence.map((c) => c.lo), hi: x.convergence.map((c) => c.hi), color: SOURCE }} sets={[{ v: x.convergence.map((c) => c.mean), color: SOURCE }]} /></>}

        {g && <details className={s.more} style={{ marginTop: 20 }}><summary>오차를 줄인 계산 기법</summary>
          <p className={s.note}>같은 수의 미래를 썼을 때 오차(분산)가 몇 배 줄었는지 먼저 시험하고, {x.method === 'qmc' ? '가장 나은 준난수(Sobol)를 썼어요.' : '대칭 난수와 대조변량을 썼어요.'} {x.seconds}초 걸렸어요.</p>
          <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th>기법</th><th>분산 감소</th></tr></thead>
            <tbody><tr><td>난수만</td><td>1배</td></tr><tr><td>대칭 난수 (antithetic)</td><td>{g.antithetic.toFixed(1)}배</td></tr><tr><td>대칭 난수 + 대조변량 (control variate)</td><td>{g.control.toFixed(1)}배</td></tr><tr><td>준난수 (Sobol QMC)</td><td>{g.qmc.toFixed(1)}배</td></tr></tbody></Table></details>}
      </>}
    </section>);
}
