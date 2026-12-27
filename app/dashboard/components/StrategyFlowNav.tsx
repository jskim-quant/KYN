'use client';
import Link from 'next/link';

/** 예전 분석 화면 두 곳을 오가는 링크. 새 흐름은 components/planner에 있다. */
export function StrategyFlowNav({ active }: { active: string }) {
  const items = [['/dashboard/scenarios', '시나리오 비교'], ['/dashboard/strategy', '심화 전략']];
  return (
    <nav aria-label="예전 분석 화면" style={{ display: 'flex', gap: 20, marginBottom: 24, fontSize: 14 }}>
      {items.map(([href, label]) => <Link key={href} href={href} aria-current={href === active ? 'page' : undefined}
        style={{ color: href === active ? 'var(--ink)' : 'var(--ink-faint)', fontWeight: href === active ? 700 : 400 }}>{label}</Link>)}
    </nav>
  );
}
