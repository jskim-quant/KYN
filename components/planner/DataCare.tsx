'use client';
import Link from 'next/link';
import { useState } from 'react';
import { createClient } from '@/lib/supabase';
import { canLock, isLocked, lock, planIn, unlock } from '@/lib/planner/backup';
import { forget, IDLE, idleMinutes, setIdleMinutes, touch } from '@/lib/planner/session';
import { NotReady, rpc } from '@/lib/planner/workspace';
import { forgetDevice } from '@/lib/planner/store';
import { usePlanner } from './Provider';
import s from './planner.module.css';

const LONG = 10;
const bye = () => { forget(); window.location.assign('/'); };

/** 내려받기, 되돌리기, 로그인 관리, 삭제 */
export default function DataCare({ fid, name }: { fid: string; name: string }) {
  const p = usePlanner();
  const [said, setSaid] = useState(''), [bad, setBad] = useState(''), [busy, setBusy] = useState(false);
  const [pw, setPw] = useState(''), [pw2, setPw2] = useState(''), [openPw, setOpenPw] = useState('');
  const [file, setFile] = useState<{ name: string; text: string } | null>(null);
  const [typed, setTyped] = useState(''), [idle, setIdle] = useState(() => idleMinutes());
  const locks = canLock();
  async function act(fn: () => Promise<string | void>) {
    setBusy(true); setBad(''); setSaid('');
    try { setSaid((await fn()) ?? ''); } catch (e) {
      setBad(e instanceof NotReady ? '아직 준비되지 않았어요. Supabase의 SQL Editor에서 supabase/migrations/005_data_governance.sql을 실행해 주세요. 003과 004를 먼저 실행해야 해요.' : e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  }
  const save = () => act(async () => {
    if (p.dirty) throw new Error('저장하지 않은 변경이 있어요. 먼저 저장해 주세요.');
    if (pw && pw.length < LONG) throw new Error(`암호는 ${LONG}자 이상이어야 해요.`);
    if (pw !== pw2) throw new Error('두 암호가 달라요.');
    const text = JSON.stringify(await rpc<unknown>(createClient(), 'export_family', { fid }), null, 1);
    const url = URL.createObjectURL(new Blob([pw ? await lock(text, pw) : text], { type: 'application/json' }));
    const a = document.createElement('a');
    a.href = url; a.download = `KYN-backup-${new Date().toLocaleDateString('sv-SE')}${pw ? '-locked' : ''}.json`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
    const had = !!pw; setPw(''); setPw2('');
    return had ? '내려받았어요. 암호를 잊으면 아무도 열 수 없어요.' : '내려받았어요. 재산 내용이 그대로 보이는 파일이니 안전한 곳에 두세요.';
  });
  const back = () => act(async () => {
    if (!file) return;
    const x = planIn(isLocked(file.text) ? await unlock(file.text, openPw) : file.text);
    if (!window.confirm(`${file.name}의 구성원 ${x.family!.members.length}명, 자산 ${x.family!.assets.length}개로 화면을 바꿀까요? 저장을 누르기 전에는 지금 저장된 내용이 그대로 있어요.`)) return;
    p.restore(x); setFile(null); setOpenPw('');
    return '불러왔어요. 가족·자산에서 확인한 뒤 저장해 주세요.';
  });
  return (
    <>
      <section className={s.section}>
        <h2>내 자료</h2>
        {bad && <p className={s.alert} role="alert">{bad}</p>}
        <p className={s.note} role="status">{said}</p>
        {fid && <>
          <h3 style={{ marginTop: 16 }}>내려받기</h3>
          <p className={s.note}>구성원, 자산, 계획, 검토 기록을 한 파일로 받아요. Supabase 무료 요금제에는 자동 백업이 없으니 가끔 받아 두세요.</p>
          {locks ? <div className={s.bar}>
            <label className={s.field}>파일 암호 (비우면 암호 없이)<input type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></label>
            {pw && <label className={s.field}>암호 다시<input type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} /></label>}
          </div> : <p className={s.caution}>이 주소에서는 파일에 암호를 걸 수 없어요. 컴퓨터에서 localhost나 https 주소로 열면 걸 수 있어요.</p>}
          <div className={s.bar}><button type="button" className={s.plain} disabled={busy} onClick={save}>자료 내려받기</button></div>
          <h3 style={{ marginTop: 28 }}>되돌리기</h3>
          <p className={s.note}>받아 둔 파일의 가족·자산과 고른 방법을 불러와요. 검토 기록과 승인은 되돌리지 않아요.</p>
          <div className={s.bar}><label className={s.field}>파일<input type="file" accept="application/json,.json" onChange={async (e) => { const f = e.target.files?.[0]; setBad(''); setFile(f && f.size < 20_000_000 ? { name: f.name, text: await f.text() } : null); }} /></label>
            {file && isLocked(file.text) && <label className={s.field}>파일 암호<input type="password" autoComplete="off" value={openPw} onChange={(e) => setOpenPw(e.target.value)} /></label>}
            <button type="button" className={s.plain} disabled={busy || !file} onClick={back}>불러오기</button></div>
        </>}
        <p className={s.note}>어떤 정보를 어디에 두는지는 <Link href="/privacy" style={{ textDecoration: 'underline' }}>개인정보 안내</Link>에 적어 뒀어요.</p>
      </section>
      <section className={s.section}>
        <h2>로그인</h2>
        <div className={s.bar}><label className={s.field}>쓰지 않으면 로그아웃<select value={idle} onChange={(e) => { const n = Number(e.target.value); setIdle(n); setIdleMinutes(n); touch(); }}>{IDLE.map(([m, label]) => <option key={m} value={m}>{label} 뒤</option>)}</select></label>
          <button type="button" className={s.plain} disabled={busy} onClick={() => act(async () => {
            if (!window.confirm('이 기기를 포함해 모든 기기에서 로그아웃할까요?')) return;
            const { error } = await createClient().auth.signOut({ scope: 'global' });
            if (error) throw new Error('로그아웃하지 못했어요. 연결을 확인해 주세요.');
            bye();
          })}>모든 기기에서 로그아웃</button></div>
        <p className={s.note}>로그아웃 시간은 이 기기에만 적용돼요. 여럿이 쓰는 기기라면 30분으로 두세요.</p>
      </section>
      <section className={s.section}>
        <h2>지우기</h2>
        {fid && <>
          <p className={s.note}>가족 자료를 지우면 구성원, 자산, 계획, 검토 기록, 공유 주소, 변경 이력이 모두 사라지고 되돌릴 수 없어요. 먼저 내려받아 두세요. 관리자만 할 수 있어요.</p>
          <div className={s.bar}><label className={s.field}>확인하려면 가족 이름 ‘{name}’을 적어 주세요<input value={typed} onChange={(e) => setTyped(e.target.value)} /></label>
            <button type="button" className={s.quiet} disabled={busy || !name || typed.trim() !== name.trim()} onClick={() => act(async () => {
              if (!window.confirm('가족 자료를 모두 지울까요? 되돌릴 수 없어요.')) return;
              await rpc(createClient(), 'delete_family', { fid, typed_name: typed }); forgetDevice(fid); bye();
            })}>가족 자료 모두 지우기</button></div>
          <div className={s.bar}><button type="button" className={s.quiet} disabled={busy} onClick={() => act(async () => {
            if (!window.confirm('이 가족에서 나갈까요? 자료는 남고, 다시 보려면 초대를 받아야 해요.')) return;
            await rpc(createClient(), 'leave_family', { fid }); forgetDevice(fid); bye();
          })}>이 가족에서 나가기</button></div></>}
        <div className={s.bar}><button type="button" className={s.quiet} disabled={busy} onClick={() => act(async () => {
          if (!window.confirm('내 계정을 지울까요? 로그인 정보와 권한이 사라져요. 다른 가족에 남긴 검토 의견과 승인 기록은 그 가족의 자료라서 이름과 함께 남아요.')) return;
          await rpc(createClient(), 'delete_account'); await createClient().auth.signOut({ scope: 'local' }).catch(() => undefined); bye();
        })}>내 계정 지우기</button></div>
      </section>
    </>);
}
