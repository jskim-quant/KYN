'use client';
import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { createClient } from '@/lib/supabase';
import { getRules } from '@/lib/succession/api';
import { checklist } from '@/lib/planner/checklist';
import { planName } from '@/lib/succession/tone';
import type { Family } from '@/lib/succession/types';
import type { Selection } from '@/lib/planner/types';
import { blocked, canSave, checkOf, DemoStore, judges, NotReady, ROLE, rpc, samePlan, STATE, stateOf, type Event, type Kind, type Role, type Share, type Store, type Version } from '@/lib/planner/workspace';
import VersionView from './VersionView';
import s from './planner.module.css';

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const when = (iso: string) => new Date(iso).toLocaleString('ko-KR', { dateStyle: 'medium', timeStyle: 'short' });
const LOG: Record<Kind, string> = { comment: '의견을 남겼어요', request: '검토를 요청했어요', withdraw: '요청을 취소했어요', check_ok: '확인했어요', check_issue: '문제가 있다고 했어요', approve: '승인했어요', reject: '돌려보냈어요' };
export const demoStore = new DemoStore(); // 예시 화면끼리 같은 기록을 본다

interface Data { me: { id: string; role: Role | null }; versions: Version[]; events: Event[] }
/** 검토 기록 묶음. now는 지금 실행 화면에 올라 있는 계획이다. */
export default function Review({ store, now, family, shareable }: { store: Store; now?: Selection | null; family?: Family | null; shareable?: boolean }) {
  const [d, setD] = useState<Data | null>(null);
  const [ready, setReady] = useState(true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState('');
  const [side, setSide] = useState<'family' | 'pro'>(store instanceof DemoStore ? store.who : 'family');
  const load = useCallback(async () => {
    try { const [me, versions, events] = await Promise.all([store.me(), store.versions(), store.events()]); setD({ me, versions, events }); setOpen((x) => (versions.some((v) => v.id === x) ? x : versions[versions.length - 1]?.id ?? '')); }
    catch (e) { if (e instanceof NotReady) setReady(false); else setError(msg(e)); }
  }, [store]);
  useEffect(() => { void load(); }, [load]);
  async function act(fn: () => Promise<unknown>) { setBusy(true); setError(''); try { await fn(); await load(); return true; } catch (e) { setError(msg(e)); return false; } finally { setBusy(false); } }

  if (!ready) return <p className={s.lead} style={{ marginTop: 8 }}>검토 기록을 담을 표가 아직 없어요. Supabase의 SQL Editor에서 <code>supabase/migrations/004_workspace.sql</code>을 한 번 실행하면 세무사를 초대하고 승인을 받을 수 있어요.</p>;
  if (!d) return error ? <p className={s.alert}>{error}</p> : <p className={s.note}>검토 기록을 불러오고 있어요.</p>;
  const cur = d.versions.find((v) => v.id === open), mine = (v: Version) => d.events.filter((e) => e.version_id === v.id);
  const last = d.versions[d.versions.length - 1], same = !!now && !!last && samePlan(last.payload.selection, now);
  const okd = [...d.versions].reverse().find((v) => stateOf(mine(v)) === 'approved');
  const save = () => act(async () => {
    const rules = await getRules().catch(() => null);
    if (!rules) throw new Error('적용한 법령을 불러오지 못해 점검표를 만들 수 없어요. 계산 서버가 켜져 있는지 확인해 주세요.');
    const id = await store.save(planName({ ...now!.plan } as never, { [now!.plan.id]: { transactions: now!.transactions } as never }, now!.names, ''), {
      selection: now!, checklist: checklist(now!, rules), family: family ?? undefined, meta: { engine: now!.engine_version, scenario: now!.scenario_id, base_year: Number(family?.assumptions.base_year ?? 0) } });
    setOpen(id);
  });
  return (
    <>
      {store instanceof DemoStore && <div className={s.caution}>
        <b>예시예요.</b> 실제 세무사의 승인이 아니고 새로고침하면 사라져요.
        <div className={s.chips} style={{ marginTop: 10 }} role="group" aria-label="누구의 화면으로 볼까요">{(['family', 'pro'] as const).map((w) => <button key={w} type="button" className={s.chip} aria-pressed={side === w}
          onClick={() => { store.who = w; setSide(w); setError(''); void load(); }}>{w === 'family' ? '가족 화면' : '세무사 화면'}</button>)}</div></div>}
      {error && <div className={s.alert} role="alert">{error}</div>}
      {now && okd && !samePlan(okd.payload.selection, now) && <div className={s.caution}><b>승인받은 계획과 지금 계획이 달라요.</b> 승인은 버전 {okd.no}에만 유효해요. 지금 계획은 다시 검토받아 주세요.</div>}
      {now && !same && canSave(d.me.role) && <div className={s.bar}><button type="button" className={s.primary} disabled={busy} onClick={save}>{d.versions.length ? '지금 계획을 새 버전으로 저장' : '검토용으로 저장하기'}</button>
        <p className={s.note} style={{ alignSelf: 'center' }}>저장한 버전은 고칠 수 없어요. 누가 언제 무엇을 봤는지 남기기 위해서예요.</p></div>}
      {!d.versions.length && !now && <p className={s.lead}>아직 저장한 버전이 없어요.</p>}
      {d.versions.length > 1 && <div className={s.chips} style={{ marginTop: 20 }} role="group" aria-label="버전">{d.versions.map((v) => <button key={v.id} type="button" className={s.chip} aria-pressed={v.id === open} onClick={() => setOpen(v.id)}>버전 {v.no} <span>{STATE[stateOf(mine(v))]}</span></button>)}</div>}
      {cur && <One key={cur.id + side} v={cur} events={mine(cur)} me={d.me} busy={busy} demo={store.mode === 'demo'} detail={!now || !samePlan(cur.payload.selection, now)} act={(k, item, body) => act(() => store.add(cur.id, k, item, body))} />}
      {cur && shareable && store.mode === 'account' && d.me.role === 'owner' && <Shares v={cur} />}
    </>);
}

function One({ v, events, me, busy, demo, detail, act }: { v: Version; events: Event[]; me: Data['me']; busy: boolean; demo: boolean; detail: boolean; act: (k: Kind, item?: string | null, body?: string) => Promise<boolean> }) {
  const [text, setText] = useState('');
  const [note, setNote] = useState<{ key: string; text: string } | null>(null);
  const st = stateOf(events), list = v.payload.checklist ?? [], judge = judges(me.role) && st === 'requested';
  const why = (k: Kind, item: string | null = null, body = '') => blocked(v, events, me, k, item, body);
  const okCount = list.filter((c) => checkOf(events, c.key)?.kind === 'check_ok').length;
  const final = [...events].reverse().find((e) => e.kind === 'approve' || e.kind === 'reject');
  const send = async (k: Kind) => { if (await act(k, null, text)) setText(''); };
  return (
    <article style={{ marginTop: 24 }}>
      <div className={s.head}><h3>버전 {v.no}: {v.title}</h3><span className={s.state} data-state={st}>{demo && st !== 'draft' ? `예시 · ${STATE[st]}` : STATE[st]}</span></div>
      <p className={s.note}>{v.author_name} ({ROLE[v.author_role]}), {when(v.created_at)}{v.content_hash && `. 내용 확인값 ${v.content_hash.slice(0, 12)}`}</p>
      {st === 'approved' && final && <p className={s.caution}><b>{final.author_name}({ROLE[final.author_role]})이 {when(final.created_at)}에 승인했어요.</b> {final.body} KYN은 승인한 사람의 세무사 자격을 확인하지 않아요.</p>}
      {st === 'rejected' && final && <p className={s.caution}><b>{final.author_name}({ROLE[final.author_role]})이 돌려보냈어요.</b> {final.body} 고친 뒤 새 버전으로 저장해 주세요.</p>}
      {detail && <VersionView payload={v.payload} />}
      <h3 style={{ marginTop: 24 }}>점검표 {okCount}/{list.length}</h3>
      <ul className={s.checks}>{list.map((c) => { const e = checkOf(events, c.key); return (
        <li key={c.key} data-state={e?.kind}>
          <div><b>{c.label}</b><p>{c.why}{c.law && <> <a href={`https://www.law.go.kr/법령/${encodeURIComponent(c.law.split(' 제')[0].replace(/ /g, '').replace(/^상증세법/, '상속세및증여세법'))}`} target="_blank" rel="noreferrer">{c.law}</a></>}</p>
            {e && <p><strong>{e.kind === 'check_ok' ? '확인' : '문제'}</strong> {e.author_name}{e.body && `: ${e.body}`}</p>}</div>
          {judge && <div className={s.chips}><button type="button" className={`${s.plain} ${s.small}`} disabled={busy || !!why('check_ok', c.key) || e?.kind === 'check_ok'} onClick={() => act('check_ok', c.key)}>확인</button>
            <button type="button" className={`${s.plain} ${s.small}`} disabled={busy} onClick={() => setNote(note?.key === c.key ? null : { key: c.key, text: '' })}>문제</button></div>}
          {judge && note?.key === c.key && <form className={s.bar} style={{ marginTop: 0, gridColumn: '1 / -1' }} onSubmit={async (q) => { q.preventDefault(); if (await act('check_issue', c.key, note.text)) setNote(null); }}>
            <label className={s.field} style={{ flex: 1 }}>무엇이 문제인가요<input autoFocus value={note.text} onChange={(q) => setNote({ key: c.key, text: q.target.value })} /></label><button className={s.plain} disabled={busy || !note.text.trim()}>남기기</button></form>}
        </li>); })}</ul>
      {st === 'draft' && !why('request') && <div className={s.bar}><button type="button" className={s.primary} disabled={busy} onClick={() => act('request')}>검토 요청하기</button></div>}
      {st === 'draft' && me.role === 'viewer' && <p className={s.note}>관리자나 편집자가 검토를 요청할 수 있어요.</p>}
      {me.role !== 'viewer' && <>
        <label className={s.field} style={{ marginTop: 20 }}>{judge ? '검토 의견 (돌려보낼 때는 꼭 적어 주세요)' : '의견'}<textarea className={s.paste} rows={3} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} /></label>
        <div className={s.bar} style={{ marginTop: 4 }}>
          {judge && <><button type="button" className={s.primary} disabled={busy || !!why('approve')} onClick={() => send('approve')}>{demo ? '예시로 승인하기' : '승인하기'}</button>
            <button type="button" className={s.plain} disabled={busy || !!why('reject', null, text)} onClick={() => send('reject')}>돌려보내기</button></>}
          <button type="button" className={s.plain} disabled={busy || !text.trim()} onClick={() => send('comment')}>의견 남기기</button>
          {!why('withdraw') && <button type="button" className={s.quiet} disabled={busy} onClick={() => act('withdraw')}>검토 요청 취소</button>}
        </div>
        {judge && why('approve') && <p className={s.note}>{why('approve')}</p>}</>}
      {events.length > 0 && <details className={s.more}><summary>기록 {events.length}개</summary><ul className={s.list}>{[...events].reverse().map((e) => <li key={e.id}>{when(e.created_at)} {e.author_name}: {e.item ? `‘${list.find((c) => c.key === e.item)?.label}’ ` : ''}{LOG[e.kind]}{e.body && `. ${e.body}`}</li>)}</ul></details>}
    </article>);
}

function Shares({ v }: { v: Version }) {
  const [rows, setRows] = useState<Share[]>([]);
  const [days, setDays] = useState(14);
  const [link, setLink] = useState('');
  const [error, setError] = useState('');
  const load = useCallback(async () => { const { data } = await createClient().from('share_links').select('id, version_id, expires_at, revoked_at, opened').eq('version_id', v.id).order('created_at'); setRows((data ?? []) as Share[]); }, [v.id]);
  useEffect(() => { void load(); }, [load]);
  const live = rows.filter((x) => !x.revoked_at && Date.parse(x.expires_at) > Date.now());
  return (
    <div style={{ marginTop: 28 }}>
      <h3>읽기 전용으로 보내기</h3>
      <p className={s.note}>주소를 아는 사람은 누구나 정한 날까지 볼 수 있어요. 가족 이름과 거래 금액은 보이고, 전체 재산 입력과 의견은 빠져요.</p>
      {error && <p className={s.alert}>{error}</p>}
      <div className={s.bar}><label className={s.field}>볼 수 있는 기간<select value={days} onChange={(e) => setDays(Number(e.target.value))}>{[3, 7, 14, 30, 90].map((n) => <option key={n} value={n}>{n}일</option>)}</select></label>
        <button type="button" className={s.plain} onClick={async () => { try { setLink(`${window.location.origin}/share/${await rpc<string>(createClient(), 'share_version', { vid: v.id, days })}`); setError(''); await load(); } catch (e) { setError(msg(e)); } }}>주소 만들기</button></div>
      {link && <label className={s.field} style={{ marginTop: 12 }}>지금만 보여요. 복사해 두세요<input readOnly value={link} onFocus={(e) => e.target.select()} /></label>}
      {live.length > 0 && <ul className={s.list}>{live.map((x) => <li key={x.id}>{when(x.expires_at)}까지, {x.opened}번 열렸어요. <button type="button" className={s.quiet} style={{ minHeight: 0 }} onClick={async () => { try { await rpc(createClient(), 'revoke_share', { sid: x.id }); await load(); } catch (e) { setError(msg(e)); } }}>막기</button></li>)}</ul>}
      <p className={s.note}><Link href="/dashboard/settings" style={{ textDecoration: 'underline' }}>설정</Link>에서 세무사를 초대하면 점검과 승인을 받을 수 있어요.</p>
    </div>);
}
