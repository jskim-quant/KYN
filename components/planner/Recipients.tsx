'use client';
import type { Asset, Family } from '@/lib/succession/types';
import { heirsFirst } from '@/lib/planner/family';
import s from './planner.module.css';

/** 이 자산을 생전에 누가 받을 수 있는지, 팔아도 되는지. 전략과 가족·자산 화면이 함께 쓴다 */
export default function Recipients({ a, f, set }: { a: Asset; f: Family; set: (x: Partial<Asset>) => void }) {
  const who = heirsFirst(a, f);
  const on = (id: string) => !Array.isArray(a.recipients) || a.recipients.includes(id);
  const flip = (id: string) => {
    const next = who.map((m) => m.id).filter((x) => (x === id ? !on(x) : on(x)));
    set({ recipients: next.length === who.length ? null : next });
  };
  return (
    <>
      <div className={s.chips} role="group" aria-label={`${a.name} 받을 사람`}>
        {a.no_transfer ? <span className={s.note} style={{ margin: 0 }}>이 자산은 그대로 둘게요.</span>
          : who.map((m) => <button key={m.id} type="button" className={s.chip} aria-pressed={on(m.id)} onClick={() => flip(m.id)}>{m.name}</button>)}
      </div>
      <div className={s.chips}>
        {!(a.kind === 'home' && a.resident !== false) && <label className={s.check}><input type="checkbox" checked={!a.no_sale && !a.no_transfer} disabled={a.no_transfer} onChange={(e) => set({ no_sale: !e.target.checked })} />팔아도 됨</label>}
        <label className={s.check}><input type="checkbox" checked={a.no_transfer} onChange={(e) => set({ no_transfer: e.target.checked })} />옮기지 않음</label>
      </div>
    </>);
}
