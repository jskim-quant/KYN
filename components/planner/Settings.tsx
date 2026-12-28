'use client';
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { createClient } from '@/lib/supabase';
import { getRules } from '@/lib/succession/api';
import type { RuleRow } from '@/lib/succession/types';
import { RULE_STATUS } from '@/lib/succession/format';
import { LawApi } from '@/components/succession/Results';
import DataCare from './DataCare';
import People from './People';
import { usePlanner } from './Provider';
import Table from '@/components/succession/Table';
import s from './planner.module.css';

const OLD = [['/dashboard/scenarios', '시나리오 비교', '저장해 둔 시나리오를 볼 수 있어요'], ['/dashboard/strategy', '심화 전략', '공익법인, 단계별 증여, 회수 전략'],
  ['/dashboard/tax', '세금 분석', '차용증, 법인전환, 자금출처 계산기'], ['/dashboard/engine-v2', '정량 엔진', '레버리지와 자산배분'],
  ['/dashboard/members', '가족 구성', '예전 구성원 입력 화면'], ['/dashboard/assets', '자산 목록', '예전 자산 입력 화면']];

export default function Settings() {
  const p = usePlanner();
  const [fid, setFid] = useState('');
  const [name, setName] = useState('');
  const [macro, setMacro] = useState<{ id?: string; base_rate_pct: number; rate_shock_pct: number }>({ base_rate_pct: 3.5, rate_shock_pct: 1.5 });
  const [rules, setRules] = useState<RuleRow[]>([]);
  const [said, setSaid] = useState('');
  useEffect(() => {
    const db = createClient();
    (async () => {
      const { data } = await db.from('profiles').select('family_id').single();
      if (!data?.family_id) return;
      setFid(data.family_id);
      const [f, m] = await Promise.all([db.from('families').select('name').eq('id', data.family_id).single(), db.from('macro_settings').select('id, base_rate_pct, rate_shock_pct').eq('family_id', data.family_id).maybeSingle()]);
      setName(f.data?.name ?? ''); if (m.data) setMacro(m.data);
    })();
    getRules().then(setRules).catch(() => setRules([]));
  }, []);
  async function saveName() {
    setSaid((await p.rename(name)) ? '이름을 저장했어요.' : '이름을 저장하지 못했어요. 다시 시도해 주세요.');
  }
  async function saveMacro() {
    const db = createClient();
    const row = { base_rate_pct: macro.base_rate_pct, rate_shock_pct: macro.rate_shock_pct };
    const { error } = macro.id ? await db.from('macro_settings').update({ ...row, updated_at: new Date().toISOString() }).eq('id', macro.id) : await db.from('macro_settings').insert({ ...row, family_id: fid });
    setSaid(error ? '금리를 저장하지 못했어요. 다시 시도해 주세요.' : '금리를 저장했어요.');
  }
  return (
    <>
      <h1>설정</h1>
      <p className={s.note} role="status">{said}</p>
      <section className={s.section} style={{ marginTop: 32 }}>
        <h2>가족 이름</h2>
        <div className={s.bar}><label className={s.field}>이름<input value={name} onChange={(e) => setName(e.target.value)} /></label>
          <button type="button" className={s.plain} disabled={!fid || !name.trim()} onClick={saveName}>이름 저장</button></div>
      </section>
      {fid && <People fid={fid} />}
      <section className={s.section}>
        <h2>계획 저장소</h2>
        {p.where === 'device' ? <><p className={s.lead} style={{ marginTop: 8 }}>계획을 담을 표가 아직 없어 이 기기에만 저장해요. 한 번만 준비하면 돼요.</p>
          <ul className={s.list}><li>Supabase에서 SQL Editor를 열어요.</li><li>저장소의 <code>supabase/migrations/003_planner_state.sql</code> 내용을 붙여 넣고 실행해요.</li><li>이 화면을 새로고침한 뒤 가족·자산에서 한 번 저장해요. 이 기기에 있던 계획이 옮겨져요.</li></ul></>
          : <p className={s.lead} style={{ marginTop: 8 }}>계획을 가족 계정에 저장하고 있어요. 같은 가족 계정이면 다른 기기에서도 보여요.</p>}
      </section>
      <section className={s.section}>
        <h2>계산에 쓰는 세법</h2>
        <p className={s.note}>원문 대조는 법령 원문과 숫자를 맞춰 봤다는 뜻이에요. 세무사 검토를 마친 규칙은 아직 없어요.</p>
        <LawApi />
        <details className={s.more}><summary>적용 중인 규칙 {rules.length}개 보기</summary><Table scroll={s.scroll} table={s.table}><thead><tr><th>법령</th><th style={{ textAlign: 'left' }}>조문</th><th>시행일</th><th>검증</th></tr></thead>
          <tbody>{rules.map((q) => <tr key={`${q.rule_id}${q.version}`}><td>{q.law}</td><td style={{ textAlign: 'left', whiteSpace: 'normal' }}>{q.article}</td><td>{q.effective_from}</td><td>{RULE_STATUS[q.status]}</td></tr>)}</tbody></Table></details>
      </section>
      <DataCare fid={fid} name={p.familyName} />
      <section className={s.section}>
        <h2>예전 화면</h2>
        <p className={s.note}>새 흐름으로 옮기기 전에 쓰던 화면이에요. 계산 방식이 달라 숫자가 서로 다를 수 있어요.</p>
        <ul className={s.list}>{OLD.map(([to, a, b]) => <li key={to}><Link href={to} style={{ textDecoration: 'underline' }}>{a}</Link>: {b}</li>)}</ul>
        <details className={s.more}><summary>예전 화면에서만 쓰는 금리</summary>
          <div className={s.bar} style={{ marginTop: 8 }}>
            <label className={s.field}>기준금리 (%)<input type="number" step="0.1" value={macro.base_rate_pct} onChange={(e) => setMacro({ ...macro, base_rate_pct: Number(e.target.value) })} /></label>
            <label className={s.field}>금리 충격 (%p)<input type="number" step="0.1" value={macro.rate_shock_pct} onChange={(e) => setMacro({ ...macro, rate_shock_pct: Number(e.target.value) })} /></label>
            <button type="button" className={s.plain} disabled={!fid} onClick={saveMacro}>금리 저장</button></div></details>
      </section>
    </>
  );
}
