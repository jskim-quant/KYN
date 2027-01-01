'use client';
import { use, useEffect, useState } from 'react';
import { createClient } from '@/lib/supabase';
import VersionView from '@/components/planner/VersionView';
import { ROLE, rpc, STATE, type Shared } from '@/lib/planner/workspace';
import s from '@/components/planner/planner.module.css';

/** 읽기 전용 공유. 주소의 열쇠는 이 화면 밖으로 보내지 않는다. */
export default function Page({ params }: { params: Promise<{ token: string }> }) {
  const { token } = use(params);
  const [x, setX] = useState<Shared | null | undefined>();
  useEffect(() => { rpc<Shared | null>(createClient(), 'open_share', { token }).then(setX).catch(() => setX(null)); }, [token]);
  const d = x?.decision, day = (t: string) => new Date(t).toLocaleDateString('ko-KR');
  return (
    <main className={s.ground}><meta name="robots" content="noindex" /><meta name="referrer" content="no-referrer" /><div className={s.page}>
      <p className="kyn-wordmark" style={{ fontSize: 22 }}>KYN</p>
      {x === undefined ? <p>불러오고 있어요.</p> : !x ? <><h1>볼 수 없는 주소예요</h1><p className={s.lead}>기간이 끝났거나 보낸 사람이 막았어요. 새 주소를 받아 주세요.</p></> : <>
        <section className={s.section}>
          <div className={s.head}><h1>{x.title}</h1><span className={s.state} data-state={x.state}>{STATE[x.state]}</span></div>
          <p className={s.note}>버전 {x.no}, {x.author_name} 작성, {day(x.created_at)}. {day(x.expires_at)}까지 볼 수 있어요.</p>
          {d && x.state !== 'draft' && <p className={s.caution}><b>{d.author_name}({ROLE[d.author_role]})이 {day(d.created_at)}에 {d.kind === 'approve' ? '승인했어요' : '돌려보냈어요'}.</b> {d.body} KYN은 승인한 사람의 세무사 자격을 확인하지 않아요.</p>}
          <VersionView payload={x.payload} />
        </section>
        <section className={s.section}><h2>확인할 것</h2><ul className={s.list}>{x.payload.checklist.map((c) => <li key={c.key}><b>{c.label}</b> {c.why}{c.law && ` (${c.law})`}</li>)}</ul></section>
        <div className={s.bar}><button type="button" className={s.plain} onClick={() => window.print()}>인쇄하기</button></div>
        <p className={s.note} style={{ marginTop: 24 }}>입력한 가정으로 계산한 추정치이고 세무 자문이 아니에요. 내용 확인값 {x.content_hash.slice(0, 16)}</p></>}
    </div></main>);
}
