'use client';
import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { createClient } from '@/lib/supabase';
import { usePlanner } from './Provider';
import s from './planner.module.css';
// 화면을 옮겨 다녀도 전략 결과의 모양이 깨지지 않게 모든 화면에서 미리 불러온다
import '@/components/succession/succession.module.css';
import '@/components/succession/Table.module.css';

const NAV = [['', '현황'], ['/family', '가족·자산'], ['/plan', '전략'], ['/execute', '실행']] as const;
const ICON: Record<string, string> = {
  '': 'M4 11 12 4l8 7v9h-5v-6H9v6H4z', '/family': 'M8 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm8 0a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM2 20v-6h9v6zm11 0v-6h9v6z',
  '/plan': 'M5 20V11h3.5v9zm5.2 0V4h3.6v16zm5.3 0v-6H19v6z', '/execute': 'M4 4h16v16H4zm4 8 3 3 5.5-6',
};
const OLD = ['/dashboard/members', '/dashboard/assets', '/dashboard/tax', '/dashboard/scenarios', '/dashboard/strategy', '/dashboard/engine-v2'];

function Account() {
  const router = useRouter();
  const path = usePathname();
  const { familyName, dirty, hasFamily, setError } = usePlanner();
  const [code, setCode] = useState('');
  const [copied, setCopied] = useState(false);
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [path]);
  const box = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === 'Escape' : !box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('pointerdown', close); document.addEventListener('keydown', close);
    return () => { document.removeEventListener('pointerdown', close); document.removeEventListener('keydown', close); };
  }, [open]);
  useEffect(() => {
    const db = createClient();
    db.auth.getUser().then(({ data }) => { if (!data.user) router.push('/auth/login'); });
    db.from('families').select('invite_code').limit(1).maybeSingle().then(({ data }) => setCode(data?.invite_code ?? ''));
  }, [router]);
  async function logout() {
    if (dirty && !window.confirm('저장하지 않은 변경이 있어요. 그래도 로그아웃할까요?')) return;
    await createClient().auth.signOut();
    window.location.assign('/');
  }
  return (
    <details ref={box} className={s.menu} open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>내 계정</summary>
      <div>
        {hasFamily && <Link href="/dashboard/family"><span>{familyName}</span><span className={s.edit}>이름 바꾸기</span></Link>}
        {hasFamily && code && <button type="button" onClick={async () => {
          try { await navigator.clipboard.writeText(code); setCopied(true); setTimeout(() => setCopied(false), 2000); } catch { setError(`초대 코드: ${code}`); }
        }}><span>초대 코드 복사</span><span>{copied ? '복사됨' : code}</span></button>}
        <Link href="/dashboard/review">검토 맡은 가족</Link>
        <Link href="/dashboard/settings">설정</Link>
        <button type="button" onClick={logout}>로그아웃</button>
      </div>
    </details>
  );
}

export default function Shell({ children }: { children: React.ReactNode }) {
  const p = usePlanner();
  const path = usePathname();
  const old = OLD.some((o) => path === o || path.startsWith(`${o}/`));
  // 오류는 맨 위에 뜬다. 아래쪽에서 단추를 눌렀어도 놓치지 않게 올려 준다
  useEffect(() => { if (p.error) window.scrollTo({ top: 0 }); }, [p.error]);
  // 예전 화면에서 고친 구성원·자산을 새 화면이 다시 읽게 한다
  const wasOld = useRef(old);
  useEffect(() => { if (wasOld.current && !old) window.location.reload(); wasOld.current = old; }, [old]);
  return (
    <>
      <header className={s.top}>
        <div className={s.topRow}>
          <Link href={p.demo ? '/' : '/dashboard'} className={`kyn-wordmark ${s.mark}`}>KYN</Link>
          <nav className={s.nav} aria-label="승계 계획">
            {NAV.map(([to, label]) => <Link key={to} href={`${p.base}${to}`} aria-current={path === `${p.base}${to}` ? 'page' : undefined}>
              <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d={ICON[to]} /></svg>{label}</Link>)}
          </nav>
          {p.demo ? <Link href="/auth/signup" className={`${s.plain} ${s.small}`}>내 가족으로 시작</Link> : <Account />}
        </div>
      </header>
      {p.demo && <div className={s.strip}><div>
        <span>예시 가족이에요. 고쳐도 저장되지 않아요.</span>
        <label className={s.pick}>사례 <select onChange={(e) => p.loadDemo(e.target.value)} defaultValue="base">
          <option value="base">토지와 상가를 가진 3대 가족</option><option value="corporate">법인 두 개를 가진 가족</option></select></label>
      </div></div>}
      {old && <div className={s.strip}><div>
        <span>예전 화면이에요. 여기서 나온 숫자는 새 계획과 계산 방식이 달라요.</span>
        <Link href="/dashboard/plan" className={s.quiet} style={{ minHeight: 0 }}>새 전략 화면으로</Link>
      </div></div>}
      {p.dirty && !old && <div className={s.strip} role="status"><div>
        <span>아직 저장하지 않았어요.</span>
        <button type="button" className={`${s.primary} ${s.small}`} disabled={p.saving} onClick={() => p.save()}>{p.saving ? '저장 중' : '저장하기'}</button>
      </div></div>}
      <main className={old ? undefined : s.ground}>
        {old ? <div className="kyn-dashboard-content">{children}</div> : (
          <div className={s.page}>
            {p.error && <div className={s.alert} role="alert" style={{ marginTop: 0, marginBottom: 24 }}>{p.error}</div>}
            {p.where === 'device' && !p.demo && path !== '/dashboard/settings' && <p className={s.caution} style={{ marginTop: 0, marginBottom: 24 }}>
              계획을 이 기기에만 저장하고 있어요. 다른 기기나 가족과 함께 보려면 <Link href="/dashboard/settings" style={{ textDecoration: 'underline' }}>설정</Link>에서 저장소를 준비하세요.</p>}
            {p.loading ? <p>가족 정보를 불러오고 있어요.</p>
              : !p.family && !['/dashboard/settings', '/dashboard/review'].includes(path) ? <NoFamily /> : children}
          </div>)}
      </main>
    </>
  );
}

function NoFamily() {
  const p = usePlanner();
  return p.demo ? <p>합성 사례를 불러오지 못했어요. 계산 서버가 켜져 있는지 확인해 주세요.</p>
    : <><h1>연결된 가족이 없어요</h1><p className={s.lead}>가족을 새로 만들거나 초대 코드로 합류하면 여기에서 계획을 시작해요.</p>
      <div className={s.bar}><Link href="/auth/signup" className={s.primary}>가족 만들기 또는 합류</Link></div></>;
}
