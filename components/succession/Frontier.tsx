'use client';
import { useMemo, useState } from 'react';
import type { Analysis, Frontier, FrontierPoint, Goal, PlanRow, Series, Spread } from '@/lib/succession/types';
import { EOK, eok, pct, signed, TAX_LABEL } from '@/lib/succession/format';
import { planName, soft, won } from '@/lib/succession/tone';
import { allowed, GOALS, REASON, why } from '@/lib/succession/frontier';
import { josa } from '@/lib/planner/tasks';
import { ticks, useWidth } from './charts';
import { Lines } from './Model';
import Table from './Table';
import s from './succession.module.css';

const HOLD = '#2F5C9E', PICK = '#A97C1E', GRID = 'rgba(20,21,24,.1)', SAFE = '#17694C', RISK = '#B4552D', NO = '#C3C6CB', INK = '#1C1D1F';
const SHADE = ['#9FB9DC', '#6E93C6', '#40699F', '#1D3A66'];
export const point = (r: Analysis, id: string): FrontierPoint | undefined => r.frontier?.points.find((p) => p.id === (id === r.benchmark_id ? 'HOLD' : id));
const label = (r: Analysis, p: FrontierPoint) => { const q = r.plans.find((x) => x.id === (p.id === 'HOLD' ? r.benchmark_id : p.id)); return q ? planName(q, r.detail, r.names, r.benchmark_id) : p.name ?? '간단히만 계산한 후보'; };
const p1 = (v: number) => pct(v, v > 0 && v < 0.1 ? 1 : 0);

/** 점 하나를 눌렀을 때 */
function PointCard({ r, p, eps, onPick }: { r: Analysis; p: FrontierPoint; eps: number; onPick: (id: string) => void }) {
  const no = why(p, eps), m = p.holdout?.m ?? p.m;
  const full = p.id !== 'HOLD' && r.plans.some((q) => q.id === p.id && q.status !== 'rejected');
  return (
    <div className={s.point}>
      <h3>{label(r, p)}</h3>
      <p className={s.note}>{no ? `제외: ${no}` : '지금 조건 안에서 할 수 있어요.'} {p.checked ? '' : `미래 ${r.frontier!.search.paths.low}가지로만 대략 계산한 값이에요.`}</p>
      <dl className={s.figures}>
        <div><dt>총세금</dt><dd>{eok(m.tax)}</dd><small>그대로 둘 때보다 {signed(-m.tax_saved)}</small></div>
        <div><dt>남는 순자산</dt><dd>{eok(m.wealth)}</dd><small>{signed(m.wealth_gain)}</small></div>
        <div><dt>돈이 모자랄 확률</dt><dd>{p1(m.short)}</dd><small>빚을 못 갚을 확률 {p1(m.insolvent)}</small></div>
        <div><dt>최악 1%의 평균 손실</dt><dd>{loss(m.cvar99)}</dd><small>CVaR 99%</small></div>
      </dl>
      {p.steps && p.steps.length > 0 && !full && <ol className={s.steps}>{p.steps.map((x, i) => <li key={i}><time>{x.year ? `${x.year}년` : '상속 뒤'}</time><div>{x.text}</div></li>)}</ol>}
      {full && <button type="button" className={s.plain} onClick={() => onPick(p.id)}>이 방법 자세히 보기</button>}
    </div>);
}
const loss = (v: number) => (v <= 0 ? '없음' : eok(v));

/** 위험, 순자산, 세금을 한 그림에 */
function Scatter({ f, eps, on, set }: { f: Frontier; eps: number; on: string; set: (id: string) => void }) {
  const W = useWidth(), H = W < 720 ? 320 : 400, L = 56, R = 16, T = 20, B = 44;
  const pts = f.points.filter((p) => !p.hard.includes('INSOLVENT') || p.checked);
  const good = pts.filter((p) => !p.hard.length);
  const range = (v: number[]) => { const a = [...v].sort((x, y) => x - y), lo = a[Math.floor(a.length * 0.01)], hi = a[Math.ceil(a.length * 0.99) - 1], g = (hi - lo || 1) * 0.08; return [lo - g, hi + g]; };
  const base = good.length > 3 ? good : pts;
  const [x0, x1] = range(base.map((p) => p.m.cvar95 / EOK)), [y0, y1] = range(base.map((p) => p.m.wealth / EOK));
  const X = (v: number) => L + ((v / EOK - x0) / (x1 - x0)) * (W - L - R), Y = (v: number) => H - B - ((v / EOK - y0) / (y1 - y0)) * (H - T - B);
  const inside = (p: FrontierPoint) => p.m.cvar95 / EOK >= x0 && p.m.cvar95 / EOK <= x1 && p.m.wealth / EOK >= y0 && p.m.wealth / EOK <= y1;
  const tax = [...good.map((p) => p.m.tax)].sort((a, b) => a - b), cut = [0.25, 0.5, 0.75].map((q) => tax[Math.floor(q * (tax.length - 1))] ?? 0);
  const tone = (v: number) => SHADE[cut.filter((c) => v > c).length];
  const ok = pts.filter((p) => allowed(p, eps));
  // 같은 위험에서 순자산이 가장 많은 점을 잇는다
  const edge = [...ok].sort((a, b) => a.m.cvar95 - b.m.cvar95).reduce<FrontierPoint[]>((q, p) => (!q.length || p.m.wealth > q[q.length - 1].m.wealth ? [...q, p] : q), []);
  const rank = (p: FrontierPoint) => (p.id === on ? 3 : p.id === 'HOLD' ? 2 : allowed(p, eps) ? 1 : 0);
  return (
    <div className={s.chart}>
      <div className={s.legend}><span>색이 진할수록 세금이 많아요</span>{SHADE.map((c, i) => <span key={c}><i style={{ background: c, width: 10, height: 10 }} />{i === 0 ? `${eok(cut[0])} 이하` : i === 3 ? `${eok(cut[2])} 넘음` : `~${eok(cut[i])}`}</span>)}<span><i style={{ background: NO, width: 10, height: 10 }} />제외</span><span><i style={{ background: INK, height: 2 }} />효율 경계</span></div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="후보마다 위험과 남는 순자산, 세금. 자세한 값은 아래 표에 있어요">
        {ticks(y0, y1).map((v) => <g key={v}><line x1={L} x2={W - R} y1={Y(v * EOK)} y2={Y(v * EOK)} stroke={GRID} /><text x={L - 8} y={Y(v * EOK) + 4} textAnchor="end">{+v.toFixed(1)}억</text></g>)}
        {ticks(x0, x1, W < 720 ? 3 : 6).map((v) => <text key={v} x={X(v * EOK)} y={H - 24} textAnchor="middle">{+v.toFixed(1)}억</text>)}
        <text x={W - R} y={H - 6} textAnchor="end">최악 5%의 평균 손실 (CVaR 95%), 왼쪽일수록 안전해요</text><text x={L + 4} y={T - 6}>남는 순자산</text>
        {edge.length > 1 && <path d={`M${edge.filter(inside).map((p) => `${X(p.m.cvar95)},${Y(p.m.wealth)}`).join('L')}`} fill="none" stroke={INK} strokeWidth={1.5} strokeDasharray="5 4" />}
        {pts.filter(inside).sort((a, b) => rank(a) - rank(b)).map((p) => { const k = rank(p); return (
          <g key={p.id} onClick={() => set(p.id)} style={{ cursor: 'pointer' }}>
            <circle cx={X(p.m.cvar95)} cy={Y(p.m.wealth)} r={11} fill="transparent" />
            <circle cx={X(p.m.cvar95)} cy={Y(p.m.wealth)} r={k === 3 ? 8 : k === 2 ? 7 : p.checked ? 5 : 3.5} fill={k === 3 ? PICK : k === 0 ? NO : tone(p.m.tax)} stroke={k === 2 ? INK : '#fff'} strokeWidth={k === 2 ? 2 : 1.5} opacity={k === 0 ? 0.6 : 1} />
          </g>); })}
        {(() => { const h = f.points.find((p) => p.id === 'HOLD'); return h && inside(h) ? <text x={X(h.m.cvar95)} y={Y(h.m.wealth) + 22} textAnchor="middle" style={{ fontWeight: 700, fill: INK }}>그대로 두면</text> : null; })()}
      </svg>
    </div>);
}

const AXIS = { gift: '증여금액', lend: '법인에 빌려주는 돈', equity: '법인 출자금' };
/** 두 변수만 바꾼 단면 */
function Slice({ f, eps }: { f: Frontier; eps: number }) {
  const q = f.slice!;
  const [at, setAt] = useState<number | null>(null);
  const W = useWidth(), H = W < 720 ? 300 : 340, L = 56, R = 20, T = 20, B = 44;
  const xs = Array.from(new Set(q.cells.map((c) => c.x))).sort((a, b) => a - b), ys = Array.from(new Set(q.cells.map((c) => c.y))).sort((a, b) => a - b);
  const xm = Math.max(...xs) * 1.05 || EOK, ym = Math.max(...ys) * 1.05;
  const X = (v: number) => L + (v / xm) * (W - L - R), Y = (v: number) => H - B - (v / ym) * (H - T - B);
  const fine = (c: (typeof q.cells)[number]) => !c.hard.length, safe = (c: (typeof q.cells)[number]) => fine(c) && (eps >= 1 || c.short <= eps);
  const top = xs.map((x) => [x, Math.max(-1, ...q.cells.filter((c) => c.x === x && fine(c)).map((c) => c.y))] as const).filter(([, y]) => y >= 0);
  const c = at === null ? null : q.cells[at];
  return (
    <div className={s.chart}>
      <div className={s.legend}><span><i style={{ background: SAFE, width: 10, height: 10 }} />조건 안</span><span><i style={{ background: RISK, width: 10, height: 10 }} />돈이 모자랄 확률이 커요</span><span><i style={{ background: NO, width: 10, height: 10 }} />할 수 없어요</span><span><i style={{ background: HOLD, height: 2 }} />담보 한도</span></div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${AXIS[q.x]}과 담보대출을 바꿔 본 실행 가능 공간`} onPointerLeave={() => setAt(null)}>
        {ticks(0, ym / EOK).map((v) => <g key={v}><line x1={L} x2={W - R} y1={Y(v * EOK)} y2={Y(v * EOK)} stroke={GRID} /><text x={L - 8} y={Y(v * EOK) + 4} textAnchor="end">{+v.toFixed(1)}억</text></g>)}
        {ticks(0, xm / EOK, W < 720 ? 3 : 6).map((v) => <text key={v} x={X(v * EOK)} y={H - 24} textAnchor="middle">{+v.toFixed(1)}억</text>)}
        <text x={W - R} y={H - 6} textAnchor="end">{AXIS[q.x]}</text><text x={L + 4} y={T - 6}>{q.asset} 담보대출</text>
        {q.ltv > 0 && q.ltv < ym && <line x1={L} x2={W - R} y1={Y(q.ltv)} y2={Y(q.ltv)} stroke={HOLD} strokeDasharray="5 4" strokeWidth={1.5} />}
        {top.length > 1 && <path d={`M${top.map(([x, y]) => `${X(x)},${Y(y) - 10}`).join('L')}`} fill="none" stroke={INK} strokeDasharray="2 4" strokeWidth={1.5} />}
        {q.cells.map((k, i) => <g key={i} onPointerEnter={() => setAt(i)} onClick={() => setAt(i)}><circle cx={X(k.x)} cy={Y(k.y)} r={14} fill="transparent" />
          {fine(k) ? <circle cx={X(k.x)} cy={Y(k.y)} r={6} fill={safe(k) ? SAFE : RISK} stroke="#fff" strokeWidth={1.5} opacity={k.approval === null ? 1 : 0.35 + 0.65 * k.approval} /> : <path d={`M${X(k.x) - 4},${Y(k.y) - 4}l8,8m0,-8l-8,8`} stroke={NO} strokeWidth={2} />}</g>)}
        <circle cx={X(q.now[0])} cy={Y(Math.min(q.now[1], ym))} r={10} fill="none" stroke={PICK} strokeWidth={3} />
      </svg>
      <p className={s.note} style={{ minHeight: 44 }}>{c ? <><b>{AXIS[q.x]} {eok(c.x)}, 대출 {eok(c.y)}</b>: {fine(c) ? `세금 ${signed(-c.tax_saved)}, 순자산 ${signed(c.wealth_gain)}, 돈이 모자랄 확률 ${p1(c.short)}` : c.hard.map((h) => REASON[h] ?? '거래 규칙에 맞지 않아요').join(', ')}{c.approval !== null && `. 원하는 만큼 승인될 확률 ${pct(c.approval)}`}</> : '금색 원이 고른 방법이에요. 점이 흐릴수록 은행이 그만큼 빌려줄 확률이 낮아요. 점을 누르면 값이 나와요.'}</p>
    </div>);
}

/** 가능한 범위: 여러 차원의 후보를 위험 지도와 단면으로 */
export function Space({ r, plan, goal, eps, onPick }: { r: Analysis; plan: PlanRow; goal: Goal; eps: number; onPick: (id: string) => void }) {
  const f = r.frontier!;
  const now = plan.id === r.benchmark_id ? 'HOLD' : plan.id;
  const [open, setOpen] = useState(now);
  const seen = f.points.find((p) => p.id === open) ?? f.points.find((p) => p.id === 'HOLD')!;
  const drop = Object.entries(f.rejected).sort((a, b) => b[1] - a[1]).slice(0, 8);
  const w = f.rolling, h = f.search.history;
  const mine = f.compare.filter((x) => x.eps === f.shortfall), wide = f.compare.filter((x) => x.eps !== f.shortfall);
  const [key, unit]: [('tax' | 'worst' | 'wealth'), string] = goal === 'tax' ? ['tax', '총세금'] : goal === 'robust' ? ['worst', '예측이 틀렸을 때 순자산'] : ['wealth', '평균 순자산'];
  return (
    <>
      <section className={s.section}>
        <h2>할 수 있는 방법을 모두 펼치면</h2>
        <p className={s.note}>점 하나가 방법 하나예요. 증여금액, 시기, 매각, 대출, 법인 출자, 투자 비중을 바꿔 {f.counts.made.toLocaleString()}개를 만들었어요. 금액은 지금 돈 가치예요. 점을 누르면 자세한 값이 나와요.</p>
        <Scatter f={f} eps={eps} on={open} set={setOpen} />
        <PointCard r={r} p={seen} eps={eps} onPick={onPick} />
      </section>
      {f.slice && <section className={s.section}><h2>얼마를 옮기고 얼마를 빌릴 수 있나</h2>
        <p className={s.note}>고른 방법에서 {AXIS[f.slice.x]}과 대출만 바꾸고 나머지는 그대로 뒀어요.</p><Slice f={f} eps={eps} /></section>}
      {w && <section className={s.section}>
        <h2>{w.year}년에 가격을 보고 다시 정하면</h2>
        {w.useful && <dl className={s.when}><div><dt>{josa(w.watch, '이/가')} 지금의 {pct(w.low)} 이하</dt><dd>{w.if_low}</dd></div><div><dt>그 사이</dt><dd>{w.if_middle}</dd></div><div><dt>지금의 {pct(w.high)} 이상</dt><dd>{w.if_high}</dd></div></dl>}
        <p className={s.note}>{w.useful ? `같은 해에 할 일을 미리 못 박아 두는 것보다 세금이 평균 ${won(w.tax_cut)}(표준오차 ${won(w.tax_se)}) 더 줄어요.` : `가격을 기다렸다 정해도 미리 정해 두는 것보다 뚜렷하게 낫지 않았어요.${w.always ? ` 가격과 상관없이 그해에 ‘${w.always}’를 더하는 것도 살펴볼 만해요.` : ' 지금 계획대로 가면 돼요.'}`} 그해까지 알 수 있는 가격만 보고 정했고, 고를 때 쓰지 않은 미래 {w.paths.toLocaleString()}가지로 확인했어요.</p>
      </section>}
      <section className={s.section}>
        <h2>단순한 방법보다 정말 나은가요?</h2>
        <p className={s.note}>같은 규칙으로 고르게 하고, 처음 보는 미래 {f.search.paths.final.toLocaleString()}가지로 채점했어요.</p>
        {[mine, wide].filter((x) => x.length).map((set) => <div key={set[0].eps} style={{ marginTop: 20 }}><h3>{set[0].eps >= 1 ? '돈이 모자랄 확률을 따지지 않으면' : `돈이 모자랄 확률 ${pct(set[0].eps)} 안에서`}</h3>
          <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th>고른 방식</th><th>{unit}</th><th>돈이 모자랄 확률</th></tr></thead>
            <tbody>{set.map((x) => { const q = x[goal]; return <tr key={x.method} data-on={x.method === '새 엔진'}><td>{x.method}</td><td>{q ? eok(q[key]) : '조건에 맞는 답이 없음'}</td><td>{q ? p1(q.short) : '-'}</td></tr>; })}</tbody></Table></div>)}
      </section>
      <section className={s.section}>
        <h2>어떻게 찾았나요?</h2>
        <p className={s.note}>방법 {f.counts.simulated.toLocaleString()}개를 미래 {f.search.paths.low}가지로 거르고, 남은 {f.counts.checked}개를 {f.search.paths.mid.toLocaleString()}가지로 다시 계산한 뒤, 추천은 새 미래 {f.search.paths.final.toLocaleString()}가지로 확인했어요. {f.search.seconds.total}초 걸렸어요.</p>
        <Lines years={h.map((x) => x.round)} at={(v) => `${v}단계`} fmt={(v) => pct(v)} label="탐색 단계마다 후보가 덮은 목표 공간의 비율" sets={[{ v: h.map((x) => x.volume), color: SAFE }]} />
        <p className={s.note}>좋은 방법들이 덮은 범위(hypervolume)예요. {f.search.converged ? '마지막에는 거의 늘지 않아 탐색이 수렴했어요.' : `마지막 세 단계에도 ${pct(f.search.late_gain)} 늘었어요. 더 오래 찾으면 조금 더 나은 답이 나올 수 있어요.`} 결과는 {f.search.label}예요. 가장 좋은 답과의 차이는 증명하지 못했어요.</p>
        <h3 style={{ marginTop: 24 }}>빠진 이유</h3>
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th>이유</th><th>방법 수</th></tr></thead><tbody>{drop.map(([c, n]) => <tr key={c}><td>{REASON[c] ?? '거래 규칙에 맞지 않아요'}</td><td>{n}</td></tr>)}</tbody></Table>
        <p className={s.note}>한 방법이 여러 이유로 빠질 수 있어요.{f.counts.review > 0 && ` 세법 해석이 분명하지 않은 ${f.counts.review}개는 계산만 하고 추천에서 뺐어요.`}</p>
      </section>
    </>);
}

const KIND: [Series, string][] = [['wealth', '순자산'], ['liquid', '현금·금융자산'], ['debt', '은행 빚'], ['tax', '낸 세금 합계'], ['estate', '부동산'], ['corp', '법인 순자산']];
const Range = ({ name, q, note, digits = 1 }: { name: string; q: Spread; note?: string; digits?: number }) => (
  <tr><td>{name}{note && <div className={s.note}>{note}</div>}</td>{(['p1', 'p5', 'p50', 'p95', 'p99'] as const).map((k) => <td key={k}>{eok(q[k], digits)}</td>)}</tr>);

/** 최악에서 최고까지 */
export function Spectrum({ r, plan }: { r: Analysis; plan: PlanRow }) {
  const p = point(r, plan.id), f = r.frontier!;
  const [k, setK] = useState<Series>('wealth');
  if (!p?.detail) return <section className={s.section}><p>이 방법은 범위를 따로 계산하지 않았어요. 위에서 추천한 방법을 고르면 볼 수 있어요.</p></section>;
  const d = p.detail, b = d.band[k], crisis = p.crisis?.[k], l = d.loan, c = f.assumptions.credit;
  const flat = b.every((x) => x.p99 < 1e6);
  return (
    <>
      <section className={s.section}>
        <h2>최악에서 최고까지 이만큼 벌어져요</h2>
        <div className={s.pills} role="group" aria-label="볼 항목">{KIND.map(([v, t]) => <button key={v} type="button" aria-pressed={k === v} onClick={() => setK(v)}>{t}</button>)}</div>
        {flat ? <p style={{ marginTop: 20 }}>{josa(KIND.find(([v]) => v === k)![1], '이/가')} 생기지 않아요.</p> : <>
          <div className={s.legend} style={{ marginTop: 16 }}><span><i style={{ background: PICK }} />가운데 값</span><span><i style={{ background: PICK, opacity: 0.25, height: 10 }} />100가지 중 90가지가 들어가는 범위</span>{crisis && <span><i style={{ background: RISK }} />복합위기가 온다면</span>}</div>
          <Lines years={b.map((x) => x.year)} fmt={(v) => eok(v, 0)} label={`${KIND.find(([v]) => v === k)![1]} 범위`} band={{ lo: b.map((x) => x.p5), hi: b.map((x) => x.p95), color: PICK }} sets={[...(crisis ? [{ v: crisis, color: RISK, width: 1.5 }] : []), { v: b.map((x) => x.p50), color: PICK }]} />
          <p className={s.note}>그해 금액이에요. 띠의 끝은 하위 5%와 상위 5% 지점이지 절대적인 최악과 최고가 아니에요.{crisis && ' 붉은 선은 확률 예측이 아니라 부동산·주식 급락, 금리 상승, 대출 거절이 한꺼번에 왔다고 정해 놓고 계산한 값이에요.'}</p></>}
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th>{f.assumptions && '분석 기간 전체'}</th><th>하위 1%</th><th>하위 5%</th><th>가운데</th><th>상위 5%</th><th>상위 1%</th></tr></thead>
          <tbody><Range name="마지막 순자산" note="지금 돈 가치" q={d.dist.wealth} /><Range name="평생 세금" note="지금 돈 가치" q={d.dist.tax} /><Range name="현금이 가장 적은 해" q={d.dist.low_cash} /><Range name="빚이 가장 많은 해" q={d.dist.debt} /></tbody></Table>
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th>손실 (지금 돈 가치)</th><th>95%</th><th>99%</th><th>99.5%</th></tr></thead>
          <tbody>{([['넘지 않을 손실 (VaR)', ['var95', 'var99', 'var995']], ['넘었을 때 평균 (CVaR)', ['cvar95', 'cvar99', 'cvar995']]] as const).map(([t, ks]) => <tr key={t}><td>{t}</td>{ks.map((x) => <td key={x}>{loss((p.holdout?.m ?? p.m)[x])}</td>)}</tr>)}</tbody></Table>
      </section>

      <section className={s.section}>
        <h2>대출은 얼마나 나올까요?</h2>
        {l.asked > 0 && <p style={{ marginTop: 8 }}>이 방법은 {won(l.asked)}을 빌려야 해요. 원하는 만큼 승인될 확률은 <b>{pct(l.approval)}</b>, 승인되면 평균 {won(l.got)}이에요.</p>}
        <p className={s.note}>담보 한도는 상한일 뿐이에요. 감정가, 임대수입, 소득, 은행의 거절까지 넣으면 실제로 받을 수 있는 돈은 이 정도예요.</p>
        <Table scroll={s.scroll} table={s.table}><thead><tr><th>담보</th><th>더 빌릴 수 있는 한도</th><th>운이 나쁜 5%</th><th>가운데</th><th>운이 좋은 5%</th><th>한 푼도 못 빌릴 확률</th></tr></thead>
          <tbody>{f.limits.map((x) => <tr key={`${x.asset_id}${x.owner}`}><td>{x.asset} ({x.owner})</td><td>{eok(x.cap)}</td><td>{eok(x.approved.p5)}</td><td>{eok(x.approved.p50)}</td><td>{eok(x.approved.p95)}</td><td>{pct(x.p_none)}</td></tr>)}</tbody></Table>
        <dl className={s.figures} style={{ marginTop: 20 }}>
          <div><dt>만기 때 일부를 갚아야 할 확률</dt><dd>{p1(l.refinance_failed)}</dd><small>{c.term}년마다 다시 심사해요</small></div>
          <div><dt>빚이 가장 많을 때</dt><dd>{eok(l.peak.p50)}</dd><small>상위 1%는 {eok(l.peak.p99)}</small></div>
          <div><dt>수입 / 대출이자</dt><dd>{l.cover_low.p50 >= 99 ? '빚 없음' : `${l.cover_low.p50.toFixed(1)}배`}</dd><small>{l.cover_low.p50 >= 99 ? '이자가 없어요' : `가장 나쁜 해 기준, 하위 5%는 ${l.cover_low.p5.toFixed(1)}배`}</small></div>
          <div><dt>부동산을 급히 팔 확률</dt><dd>{p1((p.holdout?.m ?? p.m).forced)}</dd><small>빚을 못 갚을 확률 {p1((p.holdout?.m ?? p.m).insolvent)}</small></div>
        </dl>
        <p className={s.note}>심사 기준: 담보인정비율 {pct(c.ltv)}, 임대수입이 이자의 {c.rti}배 이상이거나 소득 대비 상환액 {pct(c.dsr)} 이내, 심사 금리 +{(c.stress_rate * 100).toFixed(1)}%p, 감정가 평균 {pct(c.haircut)} 낮음, 신규 거절 {pct(c.refusal)}, 연장 거절 {pct(c.renewal_refusal)}. {f.assumptions.credit_assumed && '은행 상담 전이라 저희가 정한 보수적인 가정이에요. 거절 확률은 공개된 자료가 없어요.'}</p>
      </section>

      <section className={s.section}>
        <h2>운이 나쁜 미래에는 이것들이 함께 나빠져요</h2>
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th>평균</th><th>보통</th><th>순자산이 가장 적은 5%</th></tr></thead>
          <tbody>{Object.entries(d.joint.bad_case).map(([n, v]) => <tr key={n}><td>{n}</td><td>{n.includes('률') ? pct(v.usual, 1) : eok(v.usual)}</td><td>{n.includes('률') ? pct(v.bad, 1) : eok(v.bad)}</td></tr>)}</tbody></Table>
        <details className={s.more}><summary>서로 얼마나 함께 움직이나 (상관계수)</summary>
          <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th /> {d.joint.names.map((n) => <th key={n}>{n}</th>)}</tr></thead><tbody>{d.joint.corr.map((row, i) => <tr key={i}><td>{d.joint.names[i]}</td>{row.map((v, j) => <td key={j}>{i === j ? '1' : v.toFixed(2)}</td>)}</tr>)}</tbody></Table></details>
      </section>
      {p.holdout && <section className={s.section}>
        <h2>처음 보는 미래에서도 같았어요?</h2>
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th>그대로 둘 때와 비교</th><th>고를 때</th><th>새 미래 {p.holdout.paths.toLocaleString()}가지</th><th>표준오차</th></tr></thead>
          <tbody><tr><td>줄어든 세금</td><td>{eok(p.m.tax_saved, 2)}</td><td>{eok(p.holdout.m.tax_saved, 2)}</td><td>{eok(p.holdout.se.tax_saved, 2)}</td></tr><tr><td>늘어난 순자산</td><td>{eok(p.m.wealth_gain, 2)}</td><td>{eok(p.holdout.m.wealth_gain, 2)}</td><td>{eok(p.holdout.se.wealth_gain, 2)}</td></tr><tr><td>돈이 모자랄 확률</td><td>{p1(p.m.short)}</td><td>{p1(p.holdout.m.short)}</td><td>-</td></tr></tbody></Table>
        <p className={s.note}>모두 지금 돈 가치예요. 가정 자체가 틀릴 가능성은 스트레스 탭의 ‘가정이 틀렸다면’에서 볼 수 있어요.</p>
        <details className={s.more}><summary>세금 종류별로 보기</summary><Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th>세금</th><th>평균</th></tr></thead><tbody>{Object.entries(d.tax_by_type).sort((a, z) => z[1] - a[1]).map(([t, v]) => <tr key={t}><td>{TAX_LABEL[t] ?? t}</td><td>{eok(v)}</td></tr>)}</tbody></Table></details>
      </section>}
    </>);
}

const GROUP = { historical: '실제로 있었던 위기', hypothetical: '한 가지씩 나빠지면', combined: '한꺼번에 나빠지면' };
/** 스트레스: 확률을 붙이지 않은 가정, 거꾸로 묻기, 가정이 틀렸을 때 */
export function Stress({ r, plan }: { r: Analysis; plan: PlanRow }) {
  const p = point(r, plan.id), hold = point(r, r.benchmark_id);
  const [heat, setHeat] = useState<'wealth_gain' | 'tax_saved' | 'short'>('wealth_gain');
  if (!p?.stress || !hold?.stress) return <section className={s.section}><p>이 방법은 스트레스 시험을 하지 않았어요. 위에서 추천한 방법을 고르면 볼 수 있어요.</p></section>;
  const same = p.id === 'HOLD', y = r.family.assumptions.base_year;
  const ans = (q: NonNullable<FrontierPoint['reverse']>[number]): string => {
    const none: Record<string, string> = { rate: '15%p 올라도 그렇게 되지 않아요', estate: '90% 떨어져도 그렇게 되지 않아요', death: '언제 상속돼도 세금이 줄어요', return: '해마다 12%p 낮아도 손해가 아니에요' };
    const now: Record<string, string> = { rate: '지금도 그래요', estate: '지금도 그래요', death: '분석 기간 안에는 항상 줄지 않아요', return: '지금도 손해예요' };
    if (q.status !== 'found' || q.value === null) return q.status === 'never' ? none[q.key] : now[q.key];
    return q.key === 'death' ? `${y + q.value}년보다 일찍 상속되면 줄지 않을 수 있어요` : `${Math.abs(q.value * 100).toFixed(1)}${q.unit} ${q.key === 'rate' ? '오르면' : q.key === 'estate' ? '떨어지면' : '낮으면'}`;
  };
  return (
    <>
      <section className={s.section}>
        <h2>이런 일이 생기면 버틸 수 있을까요?</h2>
        <p className={s.note}>거래를 마친 2년 뒤에 충격이 온다고 정하고 계산했어요. 일어날 확률은 알 수 없어서 붙이지 않았어요. 금액은 지금 돈 가치예요.</p>
        {(['historical', 'hypothetical', 'combined'] as const).map((g) => <div key={g} style={{ marginTop: 24 }}><h3>{GROUP[g]}</h3>
          <Table scroll={s.scroll} table={s.table}><thead><tr><th>상황</th><th>순자산 감소</th><th>돈이 모자랄 확률</th>{!same && <><th>그대로 두면</th><th>그대로보다 순자산</th><th>그대로보다 세금</th></>}<th>빚을 못 갚을 확률</th></tr></thead>
            <tbody>{p.stress!.filter((x) => x.group === g && x.applies).map((x) => { const b = hold.stress!.find((q) => q.key === x.key); return (
              <tr key={x.key}><td>{x.name}{x.note && <div className={s.note}>{x.note}</div>}</td><td>{eok(Math.max(x.loss!, 0))}</td><td>{p1(x.short!)}</td>{!same && <><td>{p1(b!.short!)}</td><td className={x.wealth_gain! < 0 ? s.bad : ''}>{signed(x.wealth_gain!)}</td><td className={x.tax_saved! < 0 ? s.bad : ''}>{signed(-x.tax_saved!)}</td></>}<td>{p1(x.insolvent!)}</td></tr>); })}</tbody></Table></div>)}
        {p.stress.some((x) => !x.applies) && <p className={s.note}>토지 개발 무산은 입력한 개발계획이 없어 뺐어요.</p>}
      </section>
      {p.reverse && <section className={s.section}>
        <h2>어디까지 나빠지면 무너지나요?</h2>
        <dl className={s.when}>{p.reverse.map((q) => <div key={q.key}><dt>{q.question}?</dt><dd>{ans(q)}</dd></div>)}</dl>
      </section>}
      {p.heat && <section className={s.section}>
        <h2>금리와 부동산 가격이 함께 움직이면</h2>
        <div className={s.pills} role="group" aria-label="볼 값">{([['wealth_gain', '순자산 차이'], ['tax_saved', '세금 차이'], ['short', '돈이 모자랄 확률']] as const).map(([k, t]) => <button key={k} type="button" aria-pressed={heat === k} onClick={() => setHeat(k)}>{t}</button>)}</div>
        <Heat rows={p.heat} k={heat} />
      </section>}
      {p.models && <section className={s.section}>
        <h2>가정이 틀렸다면</h2>
        <p className={s.note}>같은 난수로 가정 하나씩만 바꿨어요. 그대로 둘 때와 비교한 값이에요.</p>
        <Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th>가정</th><th>세금</th><th>순자산</th><th>돈이 모자랄 확률</th></tr></thead>
          <tbody>{p.models.map((x) => <tr key={x.case}><td>{x.case}</td><td className={x.tax_saved < 0 ? s.bad : ''}>{signed(-x.tax_saved)}</td><td className={x.wealth_gain < 0 ? s.bad : ''}>{signed(x.wealth_gain)}</td><td>{p1(x.short)}</td></tr>)}</tbody></Table>
        {p.models.some((x) => x.tax_saved < 0) && <p className={s.caution}>붉은 칸처럼 가정이 바뀌면 세금이 오히려 늘 수 있어요. 부동산이 덜 오르면 상속세 자체가 줄어서 미리 옮긴 효과가 작아지기 때문이에요.</p>}
      </section>}
    </>);
}
function Heat({ rows, k }: { rows: NonNullable<FrontierPoint['heat']>; k: 'wealth_gain' | 'tax_saved' | 'short' }) {
  const xs = Array.from(new Set(rows.map((x) => x.estate))).sort((a, b) => a - b), ys = Array.from(new Set(rows.map((x) => x.rate))).sort((a, b) => b - a);
  const v = (x: (typeof rows)[number]) => (k === 'short' ? -x.short : x[k]), top = Math.max(...rows.map((x) => Math.abs(v(x))), 1e-9);
  return (
    <div className={s.heat} style={{ gridTemplateColumns: `72px repeat(${xs.length}, 1fr)` }} role="table" aria-label="금리 상승폭과 부동산 하락폭에 따른 결과">
      {ys.map((y) => <div key={y} role="row"><span role="rowheader">금리 {y ? `+${Math.round(y * 100)}%p` : '그대로'}</span>{xs.map((x) => { const c = rows.find((q) => q.estate === x && q.rate === y)!, a = Math.abs(v(c)) / top;
        return <b key={x} role="cell" style={{ background: v(c) < 0 ? `rgba(180,85,45,${0.08 + 0.42 * a})` : `rgba(23,105,76,${0.06 + 0.34 * a})` }}>{k === 'short' ? p1(c.short) : k === 'tax_saved' ? signed(-c.tax_saved) : signed(c.wealth_gain)}</b>; })}</div>)}
      <div role="row"><span role="rowheader">부동산</span>{xs.map((x) => <span key={x} role="columnheader">{x ? `${Math.round(x * 100)}%` : '그대로'}</span>)}</div>
    </div>);
}

/** 목표와 허용 확률로 고르는 자리. 화면의 주인공이다 */
export function Chooser({ r, plan, goal, eps, stops: list, set, onPick }: { r: Analysis; plan: PlanRow; goal: Goal; eps: number; stops: number[]; set: (g: Goal, e: number) => void; onPick: (id: string) => void }) {
  const f = r.frontier!;
  const out = f.points.filter((p) => !p.hard.length && !allowed(p, eps)).length, live = f.points.filter((p) => allowed(p, eps)).length;
  const id = f.stops[Object.keys(f.stops).find((k) => Number(k) === eps)!]?.[goal];
  const best = id && id !== 'HOLD' ? r.plans.find((q) => q.id === id) : undefined, bp = id ? f.points.find((q) => q.id === id) : undefined;
  const name = (q: PlanRow) => planName(q, r.detail, r.names, r.benchmark_id);
  const rows = useMemo(() => {
    const own = f.points.filter((p) => p.stress && (p.id === 'HOLD' || r.plans.some((q) => q.id === p.id && q.status !== 'rejected')));
    const key = (p: FrontierPoint) => { const m = p.m; return goal === 'tax' ? m.tax : goal === 'robust' ? -m.worst : -m.wealth; };
    const call = (p: FrontierPoint) => planName(r.plans.find((q) => q.id === (p.id === 'HOLD' ? r.benchmark_id : p.id))!, r.detail, r.names, r.benchmark_id);
    // 추천을 맨 위에 두고, 이름이 같은 방법은 하나만 보여 준다
    return own.sort((a, b) => Number(b.id === id) - Number(a.id === id) || Number(allowed(b, eps)) - Number(allowed(a, eps)) || key(a) - key(b)).filter((p, i, xs) => p.id === plan.id || xs.findIndex((q) => call(q) === call(p)) === i);
  }, [f, r, goal, eps, id, plan.id]);
  const low = Math.min(...f.points.filter((p) => p.checked && !p.hard.length && !p.review.length).map((p) => p.m.short_hi));
  const top = Math.max(...rows.map((p) => p.m.short), 0.01);
  return (
    <>
      <fieldset className={s.goals}><legend>무엇을 가장 앞에 둘까요?</legend>{GOALS.map(([g, t, d]) => <label key={g} data-on={goal === g}><input type="radio" name="goal" checked={goal === g} onChange={() => set(g, eps)} /><b>{t}</b><span>{d}</span></label>)}</fieldset>
      <label className={s.slider}><span>돈이 모자랄 확률을 어디까지 받아들일까요?<b>{eps >= 1 ? '제한 없음' : `${pct(eps)} 이하`}</b></span>
        <input type="range" min={0} max={list.length - 1} step={1} value={list.indexOf(eps)} onChange={(e) => set(goal, list[Number(e.target.value)])} aria-valuetext={eps >= 1 ? '제한 없음' : `${pct(eps)} 이하`} />
        <small>금융자산을 다 써도 모자라 대출이나 부동산 매각이 필요해질 확률이에요.</small></label>
      <dl className={s.count}><div><dt>만든 방법</dt><dd>{f.counts.made.toLocaleString()}</dd></div><div><dt>조건에 맞는 방법</dt><dd>{live.toLocaleString()}</dd></div><div><dt>위험이 커서 뺀 방법</dt><dd>{out.toLocaleString()}</dd></div></dl>
      {best && bp ? <div className={s.best} data-on={plan.id === best.id}>
        <p>이 조건에서 가장 나은 방법</p><h3>{name(best)}</h3>
        <dl className={s.figures}>
          <div><dt>총세금</dt><dd>{eok(best.metrics.tax_pv)}</dd><small>그대로 둘 때보다 {signed(best.metrics.tax_vs_hold)}</small></div>
          <div><dt>마지막 순자산</dt><dd>{eok(best.metrics.wealth_mean)}</dd><small>{signed(best.metrics.wealth_vs_hold)}</small></div>
          <div><dt>돈이 모자랄 확률</dt><dd>{p1(best.metrics.p_shortfall)}</dd><small>그대로 두면 {pct(f.hold.short)}</small></div>
          <div><dt>복합위기 때 손실</dt><dd>{eok(Math.max(bp.m.stress_loss ?? 0, 0))}</dd><small>그대로 두면 {eok(Math.max(f.hold.stress_loss ?? 0, 0))}</small></div>
        </dl>
        {eps < 1 && best.metrics.p_shortfall > eps && <p className={s.note}>고를 때는 {p1(bp.m.short)}로 조건 안이었는데, 처음 보는 미래로 다시 확인하니 {p1(best.metrics.p_shortfall)}예요. 여유를 두려면 허용 확률을 낮춰 보세요.</p>}
        {plan.id !== best.id && <button type="button" className={s.primary} onClick={() => onPick(best.id)}>이 방법 보기</button>}
      </div> : <p className={s.caution}>{id === 'HOLD' ? '이 조건에서는 지금 구조를 그대로 두는 게 가장 나아요.' : <>이 조건에 맞는 방법이 없어요. 찾은 방법 중 돈이 모자랄 확률이 가장 낮은 것도 {pct(low, 1)}예요. 허용 확률을 올리거나 팔아도 되는 자산을 늘려 보세요.</>}</p>}
      <ul className={s.rank}>{rows.map((p) => { const q = r.plans.find((x) => x.id === (p.id === 'HOLD' ? r.benchmark_id : p.id))!, no = why(p, eps); return (
        <li key={p.id} data-on={q.id === plan.id}><button type="button" onClick={() => onPick(q.id)}><b>{name(q)}</b><em data-ok={!no}>{no ? '제외' : '허용'}</em>
          <i aria-hidden="true"><u style={{ width: `${Math.max(1, (p.m.short / top) * 100)}%`, background: no ? RISK : SAFE }} /></i>
          <span>돈이 모자랄 확률 {p1(p.m.short)}, 순자산 {eok(q.metrics.wealth_mean)}, 세금 {eok(q.metrics.tax_pv)}</span></button></li>); })}</ul>
      {bp && bp.advice && bp.advice.length > 0 && best && <p className={s.note}>실행 전에 세무사 확인이 필요해요: {bp.advice.map((x) => soft(x)).slice(0, 2).join('. ')}</p>}
    </>);
}
