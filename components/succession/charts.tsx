'use client';
import { useEffect, useState } from 'react';
import type { Detail, PlanRow } from '@/lib/succession/types';
import { EOK, eok, pct } from '@/lib/succession/format';
import s from './succession.module.css';

const HOLD = '#2F5C9E';
const PICK = '#A97C1E';

/** 좁은 화면에서는 좌표계를 줄여 글자가 작아지지 않게 한다. */
export function useWidth(): number {
  const [w, setW] = useState(720);
  useEffect(() => {
    const fit = () => setW(window.innerWidth < 760 ? 360 : 720);
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
  }, []);
  return w;
}

export function ticks(lo: number, hi: number, n = 4): number[] {
  const raw = (hi - lo) / n || 1;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((k) => k >= raw) ?? raw;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(v);
  return out;
}

export function FanCompare({ hold, pick, pickName }: { hold: Detail; pick: Detail; pickName: string }) {
  const [at, setAt] = useState<number | null>(null);
  const W = useWidth(), H = W < 720 ? 240 : 300, L = 52, R = 24, T = 12, B = 28;
  const same = hold === pick;
  const a = hold.fan, b = pick.fan;
  const hi = Math.max(...a.map((x) => x.p95), ...b.map((x) => x.p95)) / EOK;
  const X = (i: number) => L + (i * (W - L - R)) / (a.length - 1);
  const Y = (v: number) => H - B - (Math.max(v, 0) / EOK / hi) * (H - T - B);
  const band = (f: Detail['fan']) =>
    `M${f.map((x, i) => `${X(i)},${Y(x.p95)}`).join('L')}L${f.map((x, i) => `${X(i)},${Y(x.p5)}`).reverse().join('L')}Z`;
  const line = (f: Detail['fan']) => `M${f.map((x, i) => `${X(i)},${Y(x.p50)}`).join('L')}`;
  const move = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const i = Math.round((((e.clientX - r.left) / r.width) * W - L) / ((W - L - R) / (a.length - 1)));
    setAt(Math.max(0, Math.min(a.length - 1, i)));
  };
  const every = Math.ceil(a.length / (W < 720 ? 4 : 6));
  return (
    <div className={s.chart}>
      <div className={s.legend}>
        <span><i style={{ background: HOLD }} />그대로 두면</span>
        {!same && <span><i style={{ background: PICK }} />{pickName}</span>}
        <span>선은 중앙값, 띠는 5~95% 범위</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} onPointerMove={move} onPointerLeave={() => setAt(null)} role="img"
        aria-label={`가족 순자산 전망. ${a[a.length - 1].year}년 중앙값: 유지 ${eok(a[a.length - 1].p50)}, 선택 전략 ${eok(b[b.length - 1].p50)}`}>
        {ticks(0, hi).map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={Y(v * EOK)} y2={Y(v * EOK)} stroke="rgba(20,21,24,.1)" />
            <text x={L - 8} y={Y(v * EOK) + 4} textAnchor="end">{v}억</text>
          </g>
        ))}
        {a.map((x, i) => (i % every === 0 ? <text key={x.year} x={X(i)} y={H - 8} textAnchor="middle">{x.year}</text> : null))}
        <path d={band(a)} fill={HOLD} opacity={0.12} />
        {!same && <path d={band(b)} fill={PICK} opacity={0.16} />}
        <path d={line(a)} fill="none" stroke={HOLD} strokeWidth={2} />
        {!same && <path d={line(b)} fill="none" stroke={PICK} strokeWidth={2} />}
        {at !== null && <line x1={X(at)} x2={X(at)} y1={T} y2={H - B} stroke="rgba(20,21,24,.4)" />}
      </svg>
      {at !== null && (
        <div className={s.tip} style={at > a.length / 2 ? { left: 56 } : { right: 12 }}>
          <b>{a[at].year}년</b><br />
          그대로 {eok(a[at].p50)} ({eok(a[at].p5)}~{eok(a[at].p95)})
          {!same && <><br />이 방법 {eok(b[at].p50)} ({eok(b[at].p5)}~{eok(b[at].p95)})</>}
        </div>
      )}
    </div>
  );
}

export function TradeOff({ plans, pareto, selected, benchmark, onPick }: {
  plans: PlanRow[]; pareto: string[]; selected: string; benchmark: string; onPick: (id: string) => void;
}) {
  const [hover, setHover] = useState<PlanRow | null>(null);
  const W = useWidth(), H = W < 720 ? 280 : 320, L = 60, R = 16, T = 16, B = 44;
  const xs = plans.map((p) => p.metrics.tax_pv / EOK), ys = plans.map((p) => p.metrics.wealth_mean / EOK);
  const pad = (lo: number, hi: number) => [lo - (hi - lo || 1) * 0.08, hi + (hi - lo || 1) * 0.08];
  const [x0, x1] = pad(Math.min(...xs), Math.max(...xs));
  const [y0, y1] = pad(Math.min(...ys), Math.max(...ys));
  const X = (v: number) => L + ((v - x0) / (x1 - x0)) * (W - L - R);
  const Y = (v: number) => H - B - ((v - y0) / (y1 - y0)) * (H - T - B);
  const rank = (p: PlanRow) => (p.id === selected ? 3 : p.id === benchmark ? 2 : pareto.includes(p.id) ? 1 : 0);
  return (
    <div className={s.chart}>
      <div className={s.legend}>
        <span><i style={{ background: PICK, height: 10, width: 10 }} />이 방법</span>
        <span><i style={{ background: HOLD, height: 10, width: 10 }} />그대로 두면</span>
        <span><i style={{ background: '#4B4D52', height: 10, width: 10 }} />효율이 좋은 방법</span>
        <span><i style={{ background: '#C3C6CB', height: 10, width: 10 }} />더 나은 방법이 있음</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="전략별 총세금과 최종 순자산. 자세한 값은 아래 표에 있어요">
        {ticks(y0, y1).map((v) => (
          <g key={v}><line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke="rgba(20,21,24,.1)" /><text x={L - 8} y={Y(v) + 4} textAnchor="end">{+v.toFixed(1)}억</text></g>
        ))}
        {ticks(x0, x1, W < 720 ? 3 : 6).map((v) => <text key={v} x={X(v)} y={H - 24} textAnchor="middle">{+v.toFixed(1)}억</text>)}
        <text x={W - R} y={H - 6} textAnchor="end">예상 총세금, 왼쪽일수록 적어요</text>
        <text x={L + 4} y={T + 2}>세금 낸 뒤 순자산</text>
        {[...plans].sort((a, b) => rank(a) - rank(b)).map((p) => {
          const r = rank(p);
          return (
            <g key={p.id} onPointerEnter={() => setHover(p)} onPointerLeave={() => setHover(null)} onClick={() => onPick(p.id)} style={{ cursor: 'pointer' }}>
              <circle cx={X(p.metrics.tax_pv / EOK)} cy={Y(p.metrics.wealth_mean / EOK)} r={14} fill="transparent" />
              <circle cx={X(p.metrics.tax_pv / EOK)} cy={Y(p.metrics.wealth_mean / EOK)} r={r >= 2 ? 7 : 5}
                fill={r === 3 ? PICK : r === 2 ? HOLD : r === 1 ? '#4B4D52' : '#C3C6CB'} stroke="#fff" strokeWidth={2} />
            </g>
          );
        })}
      </svg>
      {hover && (
        <div className={s.tip} style={{ right: 12, maxWidth: 300 }}>
          <b>{hover.name}</b><br />세금 {eok(hover.metrics.tax_pv)} · 순자산 {eok(hover.metrics.wealth_mean)}<br />대출이나 급매가 필요할 확률 {pct(hover.metrics.p_shortfall)}
        </div>
      )}
    </div>
  );
}

export interface GraphNode { id: string; name: string; level: number }
export interface GraphEdge { from: string; to: string; label: string; order: number }

/** 구성원·법인은 노드, 거래는 화살표. 번호는 실행 순서다. */
export function TransactionGraph({ nodes, edges, names }: { nodes: GraphNode[]; edges: GraphEdge[]; names: Record<string, string> }) {
  const used = new Set(edges.flatMap((e) => [e.from, e.to]));
  const all = [...nodes];
  used.forEach((id) => { if (id !== 'OUT' && !nodes.some((n) => n.id === id)) all.push({ id, name: names[id] ?? id, level: -1 }); });
  if (used.has('OUT')) all.push({ id: 'OUT', name: '외부', level: -2 });
  const rows = Array.from(new Set(all.map((n) => n.level))).sort((a, b) => b - a);
  const W = useWidth(), RH = 104, BW = W < 720 ? 84 : 124, BH = 38, H = rows.length * RH;
  const pos: Record<string, [number, number]> = {};
  rows.forEach((lv, r) => {
    const line = all.filter((n) => n.level === lv);
    line.forEach((n, i) => { pos[n.id] = [((i + 0.5) * W) / line.length, r * RH + 30]; });
  });
  const seen: Record<string, number> = {};
  return (
    <div className={s.chart}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`거래 그래프: ${edges.map((e) => `${e.order}. ${names[e.from] ?? '외부'}에서 ${names[e.to] ?? '외부'}로 ${e.label}`).join(', ')}`}>
        <defs>
          <marker id="succ-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L8,4L0,8Z" fill={PICK} /></marker>
        </defs>
        {edges.map((e) => {
          const [ax, ay] = pos[e.from], [bx, by] = pos[e.to];
          const key = [e.from, e.to].sort().join('|');
          const k = (seen[key] = (seen[key] ?? 0) + 1) - 1;
          const down = by > ay ? 1 : by < ay ? -1 : 0;
          const off = k * 26;
          const x1 = ax + (down ? off : Math.sign(bx - ax) * BW / 2), y1 = ay + (down * BH) / 2 + (down ? 0 : off / 3);
          const x2 = bx + (down ? off : -Math.sign(bx - ax) * BW / 2), y2 = by - (down * BH) / 2 + (down ? 0 : off / 3);
          const far = Math.abs(by - ay) > RH * 1.5;
          const gap = ax === bx ? ax + BW * 0.9 : (ax + bx) / 2;
          const side = Math.sign(gap - ax) || 1, back = Math.sign(gap - bx) || 1;
          const sx = ax + (side * BW) / 2, ex = bx + (back * BW) / 2, dy = k * 12;
          const d = far ? `M${sx},${ay + dy}C${gap},${ay + dy} ${gap},${by + dy} ${ex},${by + dy}` : `M${x1},${y1}L${x2},${y2}`;
          const mx = far ? (sx + 6 * gap + ex) / 8 : (x1 + x2) / 2, my = far ? (ay + by) / 2 + dy : (y1 + y2) / 2;
          return (
            <g key={e.order}>
              <path d={d} fill="none" stroke={PICK} strokeWidth={2} markerEnd="url(#succ-arrow)" />
              <circle cx={mx} cy={my} r={11} fill="#fff" stroke={PICK} strokeWidth={1.5} />
              <text x={mx} y={my + 4} textAnchor="middle" style={{ fill: '#1C1D1F', fontWeight: 700 }}>{e.order}</text>
            </g>
          );
        })}
        {all.map((n) => (
          <g key={n.id}>
            <rect x={pos[n.id][0] - BW / 2} y={pos[n.id][1] - BH / 2} width={BW} height={BH} fill={used.has(n.id) ? '#fff' : '#F4F4F5'} stroke={used.has(n.id) ? '#1C1D1F' : 'rgba(20,21,24,.2)'} />
            <text x={pos[n.id][0]} y={pos[n.id][1] + 5} textAnchor="middle" style={{ fill: '#1C1D1F', fontSize: 14 }}>{n.name}</text>
          </g>
        ))}
      </svg>
    </div>
  );
}

export function Ownership({ title, own, names }: { title: string; own: Record<string, Record<string, number>>; names: Record<string, string> }) {
  return (
    <div>
      <h3>{title}</h3>
      <div className={s.own}>
        {Object.entries(own).map(([a, shares]) => {
          const held = Object.values(shares).reduce((x, y) => x + y, 0);
          return (
            <div key={a} style={{ display: 'contents' }}>
              <span>{names[a] ?? a}</span>
              <div className={s.stack} title={Object.entries(shares).map(([m, v]) => `${names[m]} ${pct(v)}`).join(', ')}>
                {Object.entries(shares).sort((x, y) => y[1] - x[1]).map(([m, v]) => (
                  <span key={m} style={{ flex: `${v} 0 0` }}>{v > 0.12 ? `${names[m]} ${pct(v)}` : ''}</span>
                ))}
                {held < 0.995 && <span style={{ flex: `${1 - held} 0 0`, background: 'transparent', border: '1px dashed rgba(20,21,24,.3)', boxSizing: 'border-box' }}>{1 - held > 0.14 ? `매각 ${pct(1 - held)}` : ''}</span>}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
