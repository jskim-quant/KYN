'use client';
import { useState } from 'react';
import { createClient } from '@/lib/supabase';
import s from './planner.module.css';

/** 로그인은 했지만 연결된 가족이 없을 때 */
export default function JoinForm() {
  const [name, setName] = useState(''), [code, setCode] = useState(''), [bad, setBad] = useState(''), [busy, setBusy] = useState(false);
  async function go(fn: 'create_family' | 'join_family', args: Record<string, string>) {
    setBusy(true); setBad('');
    const { data, error } = await createClient().rpc(fn, args);
    if (error || data?.error) { setBad(data?.error ?? (error?.code === 'P0001' ? error.message : '연결하지 못했어요. 잠시 후 다시 해 주세요.')); setBusy(false); } else window.location.reload();
  }
  return (
    <>
      {bad && <p className={s.alert} role="alert">{bad}</p>}
      <div className={s.bar}><label className={s.field}>가족 이름<input value={name} onChange={(e) => setName(e.target.value)} /></label>
        <button type="button" className={s.primary} disabled={busy || !name.trim()} onClick={() => go('create_family', { family_name: name })}>새 가족 만들기</button></div>
      <div className={s.bar}><label className={s.field}>초대 코드<input value={code} autoComplete="off" onChange={(e) => setCode(e.target.value)} /></label>
        <button type="button" className={s.plain} disabled={busy || !code.trim()} onClick={() => go('join_family', { code })}>가족에 합류하기</button></div>
    </>);
}
