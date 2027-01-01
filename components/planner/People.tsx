'use client';
import { useCallback, useEffect, useState } from 'react';
import { createClient } from '@/lib/supabase';
import { NotReady, ROLE, ROLE_HELP, rpc, type Person, type Role } from '@/lib/planner/workspace';
import s from './planner.module.css';

type Given = Exclude<Role, 'owner'>;
const GIVEN = Object.keys(ROLE_HELP) as Given[];
const TABLE: Record<string, string> = { planner_state: '가족·자산과 계획', workspace_members: '함께 보는 사람', workspace_invites: '초대', families: '가족', past_gifts: '증여 이력', transfer_plans: '예전 이전 계획', corporations: '법인 표', debts: '부채 표', plan_versions: '검토 버전', review_events: '검토 기록', share_links: '공유 주소', assets: '자산 표', family_members: '구성원 표' };
const DID: Record<string, string> = { insert: '추가', update: '변경', delete: '삭제', approve: '승인', reject: '돌려보냄', comment: '의견', request: '검토 요청', withdraw: '요청 취소', check_ok: '점검 확인', check_issue: '점검 문제', export: '자료 내려받기', join: '합류', code: '초대 코드 만들기' };

/** 함께 보는 사람과 권한, 변경 이력 */
export default function People({ fid }: { fid: string }) {
  const [people, setPeople] = useState<Person[]>([]);
  const [me, setMe] = useState<{ id: string; role: Role | null }>({ id: '', role: null });
  const [log, setLog] = useState<{ id: number; actor: string; action: string; created_at: string }[]>([]);
  const [role, setRole] = useState<Given>('tax_professional');
  const [code, setCode] = useState('');
  const [family, setFamily] = useState('');
  const [state, setState] = useState<'load' | 'none' | 'ok'>('load');
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    const db = createClient();
    try {
      const [{ data: u }, r, list, a] = await Promise.all([db.auth.getUser(), rpc<Role | null>(db, 'workspace_role', { fid }), rpc<Person[]>(db, 'list_people', { fid }), db.from('audit_log').select('id, actor, action, created_at').eq('family_id', fid).order('id', { ascending: false }).limit(50)]);
      setMe({ id: u.user?.id ?? '', role: r }); setPeople(list ?? []); setLog((a.data ?? []) as typeof log); setState('ok');
    } catch (e) { if (e instanceof NotReady) setState('none'); else setError(e instanceof Error ? e.message : String(e)); }
  }, [fid]);
  useEffect(() => { void load(); }, [load]);
  const run = async (name: string, args: Record<string, unknown>) => { try { setError(''); const x = await rpc<string>(createClient(), name, args); await load(); return x; } catch (e) { setError(e instanceof Error ? e.message : String(e)); return null; } };
  const owner = me.role === 'owner';
  return (
    <section className={s.section}>
      <h2>함께 보는 사람</h2>
      {error && <p className={s.alert}>{error}</p>}
      {state === 'none' && <p className={s.lead} style={{ marginTop: 8 }}>사람마다 권한을 나누려면 Supabase의 SQL Editor에서 <code>supabase/migrations/004_workspace.sql</code>을 한 번 실행해 주세요. 그전에는 가족 초대 코드로 들어온 사람이 모두 고칠 수 있어요.</p>}
      {state === 'ok' && <>
        <ul className={s.checks}>{people.map((x) => <li key={x.user_id}><div><b>{x.name}</b>{x.user_id === me.id && <p>나</p>}</div>
          {owner && x.role !== 'owner' ? <div className={s.bar} style={{ marginTop: 0 }}><label className={s.field}>권한<select value={x.role} onChange={(e) => run('set_member_role', { fid, member: x.user_id, as_role: e.target.value })}>{GIVEN.map((r) => <option key={r} value={r}>{ROLE[r]}</option>)}</select></label>
            <button type="button" className={s.quiet} onClick={() => { if (window.confirm(`${x.name}님을 내보낼까요? 남긴 의견과 승인 기록은 그대로 있어요.`)) void run('set_member_role', { fid, member: x.user_id, as_role: null }); }}>내보내기</button></div> : <span>{ROLE[x.role]}</span>}</li>)}</ul>
        {owner && <><div className={s.bar}><label className={s.field}>초대할 사람의 권한<select value={role} onChange={(e) => { setRole(e.target.value as Given); setCode(''); }}>{GIVEN.map((r) => <option key={r} value={r}>{ROLE[r]}</option>)}</select></label>
          <button type="button" className={s.plain} onClick={async () => setCode((await run('invite_member', { fid, as_role: role })) ?? '')}>초대 코드 만들기</button></div>
          <p className={s.note}>{ROLE[role]}: {ROLE_HELP[role]}. KYN은 초대받은 사람의 세무사 자격을 확인하지 않아요.</p>
          <div className={s.bar}><button type="button" className={s.plain} onClick={async () => setFamily((await run('new_family_code', { fid })) ?? '')}>같이 고칠 가족의 가입 코드 만들기</button></div>
          {family && <label className={s.field} style={{ marginTop: 12 }}>7일 동안 쓸 수 있어요. 새로 만들면 앞의 코드는 막혀요. 받는 사람은 가입할 때 ‘초대 코드 합류’에 넣어요<input readOnly value={family} onFocus={(e) => e.target.select()} /></label>}
          {code && <label className={s.field} style={{ marginTop: 12 }}>7일 안에 한 번 쓸 수 있어요. 받는 사람은 로그인한 뒤 ‘내 계정 &gt; 검토 맡은 가족’에 넣어요<input readOnly value={code} onFocus={(e) => e.target.select()} /></label>}
          <details className={s.more}><summary>변경 이력</summary>{log.length ? <ul className={s.list}>{log.map((x) => { const [t, op, kind] = x.action.split(':'); return <li key={x.id}>{new Date(x.created_at).toLocaleString('ko-KR', { dateStyle: 'medium', timeStyle: 'short' })} {people.find((q) => q.user_id === x.actor)?.name ?? '나간 사람 또는 관리 도구'}: {TABLE[t] ?? t} {DID[kind] ?? DID[op] ?? op}</li>; })}</ul> : <p className={s.note}>아직 기록이 없어요.</p>}</details></>}
      </>}
    </section>);
}
