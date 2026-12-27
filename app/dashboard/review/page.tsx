'use client';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { createClient } from '@/lib/supabase';
import Review from '@/components/planner/Review';
import { accountStore, NotReady, ROLE, rpc, type Role } from '@/lib/planner/workspace';
import s from '@/components/planner/planner.module.css';

interface Space { family_id: string; name: string; role: Role; waiting: number }
/** 세무사와 검토자가 맡은 가족을 보는 자리. 메뉴에는 없고 내 계정에서 들어온다. */
export default function Page() {
  const [list, setList] = useState<Space[] | null>(null);
  const [on, setOn] = useState('');
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    try { const x = (await rpc<Space[]>(createClient(), 'my_workspaces')) ?? []; setList(x); setOn((o) => o || (x.find((q) => q.waiting > 0) ?? x[0])?.family_id || ''); }
    catch (e) { setList([]); setError(e instanceof NotReady ? '검토 기능을 담을 표가 아직 없어요. supabase/migrations/004_workspace.sql을 한 번 실행해 주세요.' : e instanceof Error ? e.message : String(e)); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const store = useMemo(() => (on ? accountStore(createClient(), on) : null), [on]);
  return (
    <>
      <h1>검토 맡은 가족</h1>
      {error && <div className={s.alert} role="alert">{error}</div>}
      {list && list.length > 0 && <div className={s.options}>{list.map((x) => <button key={x.family_id} type="button" className={s.option} aria-pressed={on === x.family_id} onClick={() => setOn(x.family_id)}><span>{ROLE[x.role]}</span><b>{x.name}</b><em>{x.waiting ? `검토를 기다리는 버전 ${x.waiting}개` : '기다리는 요청이 없어요'}</em></button>)}</div>}
      {store && <section className={s.section}><h2>{list?.find((x) => x.family_id === on)?.name}</h2><Review key={on} store={store} shareable /></section>}
      <section className={s.section}><h2>초대 코드 넣기</h2>
        <form className={s.bar} onSubmit={async (e) => { e.preventDefault(); try { setError(''); const f = await rpc<string>(createClient(), 'accept_invite', { code, my_name: name }); setCode(''); setOn(f); await load(); } catch (q) { setError(q instanceof Error ? q.message : String(q)); } }}>
          <label className={s.field}>초대 코드<input value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" /></label><label className={s.field}>기록에 남길 이름<input value={name} onChange={(e) => setName(e.target.value)} /></label>
          <button className={s.plain} disabled={!code.trim() || !name.trim()}>맡기</button></form></section>
    </>);
}
