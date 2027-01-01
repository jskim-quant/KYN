'use client';
import type { Calibration } from '@/lib/succession/types';
import { Lines } from './Model';
import { pct } from '@/lib/succession/format';

/** 그해까지의 자료만으로 다음 해를 예측했다면 실제가 범위 안에 들었는지 */
export default function Backtest({ c, note }: { c: Calibration; note: string }) {
  const b = c.backtest;
  if (!b) return <p className={note}>자료가 짧아서 과거로 시험해 보지 못했어요.</p>;
  const hit = Math.round(b.coverage * b.n);
  return (
    <>
      <Lines years={Array.from({ length: b.n }, (_, i) => c.years[1] - b.n + 1 + i)} fmt={(v) => `${(v * 100).toFixed(0)}%`} label={`${c.source.name} 예측과 실제`} main="실제"
        band={{ lo: b.rows.map((r) => r[1]), hi: b.rows.map((r) => r[2]), color: '#2F5C9E' }} sets={[{ v: b.rows.map((r) => r[0]), color: '#2F5C9E', width: 1.5, opacity: 0.7 }, { v: b.rows.map((r) => r[3]), color: '#A97C1E' }]} />
      <p className={note}>굵은 금색 선이 실제, 파란 띠가 그때까지 자료로 낸 90% 예측 범위예요. {b.n}년 중 {hit}년이 범위 안이었어요({pct(b.coverage)}).
        {b.p_value < 0.05 ? ' 90%와 차이가 커서 이 자료로는 범위를 믿기 어려워요.' : ''}{b.mae < b.mae_flat * 0.95 ? ' 가격이 그대로라고 보는 것보다 예측이 나았어요.' : ' 다음 해 등락은 거의 맞히지 못했어요.'}</p>
    </>);
}
