'use client';
import { useState } from 'react';
import type { Analysis, PlanRow, Transaction } from '@/lib/succession/types';
import { EOK, eok, signed, TAX_LABEL } from '@/lib/succession/format';
import { allocation, flows, FLOW, waterfall } from '@/lib/succession/flow';
import { title } from '@/lib/planner/tasks';
import { ticks, useWidth } from './charts';
import Table from './Table';
import s from './succession.module.css';

const HOLD = '#2F5C9E', PICK = '#A97C1E', UP = '#B4552D', DOWN = '#17694C', INK = '#1C1D1F', GRID = 'rgba(20,21,24,.1)';
export const KIND_COLOR = [HOLD, PICK, '#0E8C72', '#8E4B9E'];

/** 세금이 어디서 줄고 어디서 느는지 */
export function Waterfall({ r, plan }: { r: Analysis; plan: PlanRow }) {
  const hold = r.plans.find((p) => p.id === r.benchmark_id)!;
  const W = useWidth(), rows = waterfall(hold.metrics.tax_by_type, plan.metrics.tax_by_type);
  const [at, setAt] = useState<number | null>(null);
  if (plan.id === hold.id || rows.length < 3) return null;
  const L = W < 720 ? 112 : 168, R = 64, h = 30, H = rows.length * h + 8, hi = Math.max(...rows.map((x) => Math.max(x.lo, x.hi))), X = (v: number) => L + (v / hi) * (W - L - R);
  return (
    <section className={s.section}>
      <h2>세금은 여기서 줄고 여기서 늘어요</h2>
      <p className={s.note}>낼 때의 금액을 더한 평균이에요. 위에 나온 총세금은 지금 돈 가치라 숫자가 달라요.</p>
      <div className={s.chart}>
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`그대로 두면 ${eok(rows[0].hi)}, 이 방법은 ${eok(rows[rows.length - 1].hi)}. 세금 종류별 차이는 ${rows.slice(1, -1).map((x) => `${TAX_LABEL[x.key] ?? x.key} ${signed(x.value)}`).join(', ')}`}>
          {rows.map((x, i) => { const y = 4 + i * h, a = X(Math.min(x.lo, x.hi)), b = X(Math.max(x.lo, x.hi)), whole = i === 0 || i === rows.length - 1; return (
            <g key={x.key} onPointerEnter={() => setAt(i)} onPointerLeave={() => setAt(null)}>
              <rect x={0} y={y} width={W} height={h} fill={at === i ? 'rgba(20,21,24,.04)' : 'transparent'} />
              <text x={L - 10} y={y + 19} textAnchor="end" style={{ fill: INK, fontWeight: whole ? 700 : 400 }}>{x.key === 'hold' ? '그대로 두면' : x.key === 'plan' ? '이 방법' : (TAX_LABEL[x.key] ?? x.key).replace(/\(.*\)/, '')}</text>
              <rect x={a} y={y + 6} width={Math.max(b - a, 2)} height={h - 12} fill={x.key === 'hold' ? HOLD : x.key === 'plan' ? PICK : x.value < 0 ? DOWN : UP} />
              {i < rows.length - 1 && <line x1={X(x.hi)} x2={X(x.hi)} y1={y + h - 6} y2={y + h + 6} stroke={INK} strokeWidth={1} opacity={0.4} />}
              <text x={b + 6} y={y + 19} style={{ fill: INK }}>{whole ? eok(x.hi) : signed(x.value)}</text>
            </g>); })}
        </svg></div>
    </section>);
}

/** 자산이 누구에게서 누구에게로 얼마나 가는지. 굵기가 금액이다 */
export function Sankey({ r, plan }: { r: Analysis; plan: PlanRow }) {
  const W = useWidth(), f = flows(r.detail[plan.id]?.transactions ?? [], r.names);
  const [on, setOn] = useState<number | null>(null);
  if (!f.length) return null;
  const GAP = 10, side = (k: 'from' | 'to') => { const m = new Map<string, number>(); f.forEach((x) => m.set(x[k], (m.get(x[k]) ?? 0) + x.value)); return Array.from(m).sort((a, b) => b[1] - a[1]); };
  const A = side('from'), B = side('to'), total = f.reduce((q, x) => q + x.value, 0), n = Math.max(A.length, B.length), k = Math.max(200, n * 40) / total;
  // 얇은 막대도 이름과 금액 두 줄이 겹치지 않을 만큼 자리를 준다
  const slot = (v: number) => Math.max(v * k, 34), tall = (xs: [string, number][]) => xs.reduce((q, [, v]) => q + slot(v), 0) + (xs.length - 1) * GAP, H = Math.max(tall(A), tall(B)) + 16;
  const place = (xs: [string, number][]) => { let y = 8 + (H - 16 - tall(xs)) / 2; return new Map(xs.map(([id, v]) => { const q = { y: y + (slot(v) - v * k) / 2, h: v * k, v, used: 0 }; y += slot(v) + GAP; return [id, q]; })); };
  const pa = place(A), pb = place(B), x0 = W < 720 ? 84 : 150, x1 = W - x0, mid = (x0 + x1) / 2;
  const paths = f.map((x) => { const a = pa.get(x.from)!, b = pb.get(x.to)!, t = x.value * k, y0 = a.y + a.used, y1 = b.y + b.used; a.used += t; b.used += t; return { ...x, d: `M${x0},${y0}C${mid},${y0} ${mid},${y1} ${x1},${y1}V${y1 + t}C${mid},${y1 + t} ${mid},${y0 + t} ${x0},${y0 + t}Z` }; });
  const used = FLOW.map((l, i) => [l, i] as const).filter(([, i]) => f.some((x) => x.group === i));
  return (
    <section className={s.section}>
      <h2>자산이 이만큼씩 옮겨 가요</h2>
      <p className={s.note}>{on === null ? '굵을수록 큰 금액이에요. 매매는 넘어간 자산만 그렸고, 같은 금액의 대금이 반대로 오가요.' : `${paths[on].from}에서 ${paths[on].to}(으)로 ${FLOW[paths[on].group]} ${eok(paths[on].value)}`}</p>
      <div className={s.legend} style={{ marginTop: 10 }}>{used.map(([l, i]) => <span key={l}><i style={{ background: KIND_COLOR[i], width: 10, height: 10 }} />{l}</span>)}</div>
      <div className={s.chart}><svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={f.map((x) => `${x.from}에서 ${x.to}(으)로 ${FLOW[x.group]} ${eok(x.value)}`).join(', ')}>
        {paths.map((x, i) => <path key={i} d={x.d} fill={KIND_COLOR[x.group]} opacity={on === null ? 0.45 : on === i ? 0.75 : 0.15} onPointerEnter={() => setOn(i)} onPointerLeave={() => setOn(null)} onClick={() => setOn(i)} />)}
        {([[pa, x0 - 6, 'end', x0 - 12], [pb, x1, 'start', x1 + 12]] as const).map(([m, x, anchor, tx], j) => Array.from(m).map(([id, q]) => <g key={`${j}${id}`}><rect x={x} y={q.y} width={6} height={Math.max(q.h, 2)} fill={INK} />
          <text x={tx} y={q.y + q.h / 2 - 2} textAnchor={anchor} style={{ fill: INK, fontWeight: 700 }}>{id}</text><text x={tx} y={q.y + q.h / 2 + 14} textAnchor={anchor}>{eok(q.v)}</text></g>))}
      </svg></div>
    </section>);
}

/** 무엇으로 갖고 있는지. 지금, 그대로 뒀을 때, 이 방법 */
export function Allocation({ r, plan }: { r: Analysis; plan: PlanRow }) {
  const rows = allocation(r, plan.id);
  if (rows.length < 2) return null;
  const top = Math.max(...rows.map((x) => x.parts.reduce((q, y) => q + y.value, 0)));
  const names = ['부동산', '현금·금융자산', '법인'];
  return (
    <section className={s.section}>
      <h2>무엇으로 갖고 있게 되나요?</h2>
      <p className={s.note}>빚을 빼기 전 금액이고, 앞날은 가운데 값이에요. 그해 돈으로 적었어요.</p>
      <div className={s.legend} style={{ marginTop: 10 }}>{names.map((n, i) => rows.some((x) => x.parts[i].value > 1e6) && <span key={n}><i style={{ background: KIND_COLOR[i], width: 10, height: 10 }} />{n}</span>)}</div>
      <div className={s.alloc}>{rows.map((x) => { const sum = x.parts.reduce((q, y) => q + y.value, 0); return (
        <div key={x.name}><span>{x.name}<b>{eok(sum)}</b></span><div style={{ width: `${(sum / top) * 100}%` }}>{x.parts.map((y, i) => y.value > 1e6 && <i key={i} style={{ flexGrow: y.value, background: KIND_COLOR[i] }} title={`${names[i]} ${eok(y.value)}`}>{y.value / top > 0.12 && `${Math.round((y.value / sum) * 100)}%`}</i>)}</div></div>); })}</div>
      <details className={s.more}><summary>표로 보기</summary><Table scroll={s.scroll} table={`${s.table} ${s.tight}`} stack={false}><thead><tr><th />{names.map((n) => <th key={n}>{n}</th>)}</tr></thead><tbody>{rows.map((x) => <tr key={x.name}><td>{x.name}</td>{x.parts.map((y, i) => <td key={i}>{eok(y.value)}</td>)}</tr>)}</tbody></Table></details>
    </section>);
}

/** 언제 무엇을 넘기는지 한 줄에 */
export function Timeline({ r, plan }: { r: Analysis; plan: PlanRow }) {
  const W = useWidth(), y0 = r.family.assumptions.base_year, T = r.family.assumptions.horizon;
  const deals = (r.detail[plan.id]?.transactions ?? []).filter((t) => t.probability > 0.005 && t.kind !== 'invest');
  const old = (r.model?.survival ?? []).map((x) => ({ name: x.name, t: x.p.findIndex((p) => p < 0.5) })).filter((x) => x.t > 0 && x.t <= T);
  const rows: { name: string; at: { t: number; v: number; p: number }[] }[] = [];
  deals.forEach((t: Transaction) => { const n = title(t, r.names), q = rows.find((x) => x.name === n) ?? (rows.push({ name: n, at: [] }), rows[rows.length - 1]); q.at.push({ t: t.year - y0, v: t.market_value ?? t.cash ?? 0, p: t.probability }); });
  if (!rows.length) return null;
  const row = 44, B = 26, H = rows.length * row + B + (old.length ? 20 : 0), X = (t: number) => 12 + (t / Math.max(T, 1)) * (W - 60), big = Math.max(...rows.flatMap((x) => x.at.map((q) => q.v)), 1);
  return (
    <section className={s.section}>
      <h2>언제 무엇을 넘기나요?</h2>
      <p className={s.note}>원이 클수록 큰 금액이에요. 흐린 원은 조건이 맞을 때만 하는 거래예요.</p>
      <div className={s.chart}><svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={rows.map((x) => `${x.name} ${x.at.map((q) => `${y0 + q.t}년`).join(', ')}`).join('. ')}>
        {ticks(0, T, W < 720 ? 4 : 8).filter(Number.isInteger).map((t) => <g key={t}><line x1={X(t)} x2={X(t)} y1={0} y2={rows.length * row} stroke={GRID} /><text x={X(t)} y={rows.length * row + 18} textAnchor={t === 0 ? 'start' : 'middle'}>{y0 + t}</text></g>)}
        {old.map((x) => <g key={x.name}><line x1={X(x.t)} x2={X(x.t)} y1={0} y2={rows.length * row} stroke={HOLD} strokeDasharray="4 4" /></g>)}
        {old.length > 0 && <text x={12} y={H - 4}>점선: 상속이 일어날 확률이 절반을 넘는 해 ({old.map((x) => `${x.name} ${y0 + x.t}`).join(', ')})</text>}
        {rows.map((x, i) => { const cy = i * row + 30; return <g key={x.name}><text x={12} y={cy - 14} style={{ fill: INK }}>{x.name}</text><line x1={12} x2={W - 48} y1={cy} y2={cy} stroke={GRID} />
          {x.at.map((q, j) => <circle key={j} cx={X(q.t)} cy={cy} r={4 + 6 * Math.sqrt(q.v / big)} fill={PICK} opacity={0.25 + 0.75 * q.p}><title>{`${y0 + q.t}년 ${(q.v / EOK).toFixed(1)}억`}</title></circle>)}</g>; })}
      </svg></div>
    </section>);
}
