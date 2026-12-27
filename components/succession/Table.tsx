'use client';
import { useEffect, useRef } from 'react';
import t from './Table.module.css';

/** 표. 휴대폰에서 카드로 바뀔 때 쓸 이름을 머리글에서 읽어 각 칸에 붙인다. */
export default function Table({ scroll, table, stack = true, children }: { scroll: string; table: string; stack?: boolean; children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = ref.current!;
    const heads = Array.from(box.querySelectorAll('thead th')).map((h) => h.textContent ?? '');
    box.dataset.stack = String(stack && heads.length > 3);
    // display를 바꾸면 화면 낭독기가 표로 읽지 못하므로 역할을 직접 적는다
    box.querySelector('table')?.setAttribute('role', 'table');
    box.querySelectorAll('tr').forEach((r) => r.setAttribute('role', 'row'));
    box.querySelectorAll('th').forEach((h) => h.setAttribute('role', 'columnheader'));
    box.querySelectorAll('tbody tr').forEach((r) => Array.from(r.children).forEach((c, i) => { c.setAttribute('role', 'cell'); c.setAttribute('data-label', heads[i] ?? ''); }));
  });
  return <div ref={ref} className={`${scroll} ${t.wrap}`}><table className={table}>{children}</table></div>;
}
