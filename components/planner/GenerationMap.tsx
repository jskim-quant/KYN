'use client';
import type { Family } from '@/lib/succession/types';
import { eok } from '@/lib/succession/format';
import { generations } from '@/lib/planner/family';
import s from './planner.module.css';

/** 세대마다 한 줄. 칸의 폭은 그 사람의 순자산이고, 세 줄이 같은 축척을 쓴다. */
export default function GenerationMap({ family, worth, scale, selected, onPick }: {
  family: Family; worth: Record<string, number>; scale?: number; selected?: string; onPick?: (id: string) => void;
}) {
  const rows = generations(family.members);
  const sums = rows.map((r) => r.reduce((a, m) => a + Math.max(0, worth[m.id] ?? 0), 0));
  const max = Math.max(1, scale ?? 0, ...sums);
  const all = sums.reduce((a, b) => a + b, 0) || 1;
  return (
    <div className={s.map}>
      {rows.map((r, i) => (
        <div key={i} className={s.gen}>
          <div className={s.genName}><b>{i + 1}세대</b><span>{eok(sums[i])}, 전체의 {Math.round((sums[i] / all) * 100)}%</span></div>
          <div className={s.lane}>
            {r.map((m) => {
              const v = Math.max(0, worth[m.id] ?? 0);
              const Box = onPick ? 'button' : 'div';
              return (
                <Box key={m.id} className={s.person} data-heavy={v / all >= 0.25} data-on={selected === m.id} style={{ flex: `${v / max} 1 0` }}
                  {...(onPick ? { type: 'button' as const, onClick: () => onPick(m.id), 'aria-pressed': selected === m.id } : {})}>
                  <b>{m.name}</b><span>{eok(worth[m.id] ?? 0)}</span>
                </Box>);
            })}
            <div className={s.rest} style={{ flexGrow: Math.max(0, 1 - sums[i] / max) }} />
          </div>
        </div>))}
    </div>
  );
}
export const generationTotals = (family: Family, worth: Record<string, number>) =>
  generations(family.members).map((r) => r.reduce((a, m) => a + Math.max(0, worth[m.id] ?? 0), 0));
