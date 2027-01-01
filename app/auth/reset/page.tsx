'use client';
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { createClient } from '@/lib/supabase';
import { forget } from '@/lib/planner/session';
import s from '@/components/planner/planner.module.css';

const LONG = 10;
type Step = 'wait' | 'ask' | 'sent' | 'set';

/** 비밀번호 다시 정하기. 메일의 주소로 돌아오면 ?code=가 붙어 있고, 로그인 라이브러리가 한 번만 쓸 수 있는 로그인으로 바꿔 준다. */
export default function ResetPage() {
  const [step, setStep] = useState<Step>('wait'), [bad, setBad] = useState(''), [busy, setBusy] = useState(false);
  const [email, setEmail] = useState(''), [pw, setPw] = useState(''), [pw2, setPw2] = useState('');
  useEffect(() => {
    const q = new URLSearchParams(window.location.search), h = new URLSearchParams(window.location.hash.slice(1));
    const back = q.has('code') || h.has('access_token'), failed = q.has('error') || h.has('error');
    let on = true;
    (async () => {
      const { data } = back ? await createClient().auth.getSession() : { data: { session: null } };
      if (!on) return;
      if (data.session) { window.history.replaceState(null, '', '/auth/reset'); setStep('set'); return; }
      if (back || failed) setBad('이 주소는 이미 썼거나 기한이 지났어요. 메일을 요청한 브라우저에서 열어야 해요. 다시 받아 주세요.');
      setStep('ask');
    })();
    return () => { on = false; };
  }, []);
  async function ask(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setBad('');
    const { error } = await createClient().auth.resetPasswordForEmail(email.trim(), { redirectTo: `${window.location.origin}/auth/reset` });
    setBusy(false);
    if (error) setBad(error.status === 429 ? '메일을 너무 자주 요청했어요. 한 시간 뒤에 다시 해 주세요.' : '메일을 보내지 못했어요. 연결을 확인하고 다시 해 주세요.');
    else setStep('sent');
  }
  async function change(e: React.FormEvent) {
    e.preventDefault(); setBad('');
    if (pw.length < LONG) return setBad(`비밀번호는 ${LONG}자 이상이어야 해요.`);
    if (pw !== pw2) return setBad('두 비밀번호가 달라요.');
    setBusy(true);
    const auth = createClient().auth, { error } = await auth.updateUser({ password: pw });
    if (error) { setBusy(false); return setBad(error.code === 'same_password' ? '전과 같은 비밀번호예요. 다른 것으로 정해 주세요.' : error.code === 'weak_password' ? '너무 쉬운 비밀번호예요. 더 길게 정해 주세요.' : '바꾸지 못했어요. 메일을 다시 받아 주세요.'); }
    await auth.signOut({ scope: 'others' }).catch(() => undefined); // 전에 로그인해 둔 다른 기기는 모두 내보낸다
    forget(); window.location.assign('/dashboard');
  }
  return (
    <main className={s.ground} style={{ minHeight: '100vh' }}><div className={s.page} style={{ maxWidth: 480 }}>
      <p className="kyn-wordmark" style={{ fontSize: 22 }}><Link href="/">KYN</Link></p>
      <h1>비밀번호 다시 정하기</h1>
      {bad && <p className={s.alert} role="alert">{bad}</p>}
      {step === 'wait' && <p className={s.lead}>확인하고 있어요.</p>}
      {step === 'ask' && <form onSubmit={ask}>
        <p className={s.lead}>가입한 이메일로 비밀번호를 바꿀 수 있는 주소를 보내 드려요.</p>
        <label className={s.field}>이메일<input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <div className={s.bar}><button type="submit" className={s.primary} disabled={busy || !email.trim()}>메일 받기</button></div>
      </form>}
      {step === 'sent' && <p className={s.lead} role="status">가입된 이메일이라면 곧 메일이 도착해요. 지금 이 브라우저에서 메일의 주소를 열어 주세요. 안 보이면 스팸함도 확인해 주세요.</p>}
      {step === 'set' && <form onSubmit={change}>
        <p className={s.lead}>새 비밀번호를 정해 주세요. 다른 기기에서는 로그아웃돼요.</p>
        <label className={s.field}>새 비밀번호 ({LONG}자 이상)<input type="password" required autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></label>
        <label className={s.field} style={{ marginTop: 12 }}>한 번 더<input type="password" required autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} /></label>
        <div className={s.bar}><button type="submit" className={s.primary} disabled={busy || !pw || !pw2}>비밀번호 바꾸기</button></div>
      </form>}
      <p className={s.note} style={{ marginTop: 24 }}><Link href="/auth/login" style={{ textDecoration: 'underline' }}>로그인으로 돌아가기</Link></p>
    </div></main>);
}
