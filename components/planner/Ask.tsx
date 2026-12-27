'use client';
import { useState } from 'react';
import { askAdvisor, type Reply } from '@/lib/succession/api';
import { draft, type Draft } from '@/lib/planner/draft';
import { josa } from '@/lib/planner/tasks';
import { soft } from '@/lib/succession/tone';
import { usePlanner } from './Provider';
import s from './planner.module.css';

/** 계산 결과와 규칙 파일에서만 찾아 답한다. 외부 AI로 보내지 않는다. */
export default function Ask({ plan }: { plan?: string }) {
  const p = usePlanner();
  const [q, setQ] = useState('');
  const [log, setLog] = useState<{ q: string; a?: Reply; d?: Draft; used?: boolean; error?: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const land = p.family?.assets.find((a) => a.kind === 'land' || a.kind === 'commercial')?.name;
  const tips = plan ? ['이 방법을 왜 추천해?', '이 방법의 위험은?', '다른 방법과 비교해줘', ...(land ? [`${josa(land, '은/는')} 팔지 말고 다시`] : [])] : ['증여 공제 한도 알려줘', '연부연납은 몇 년까지 돼?', '무이자로 빌려줘도 돼?', '상속세는 언제까지 신고해?'];
  async function send(text: string) {
    if (text.trim().length < 2 || busy) return;
    const d = p.family && draft(text, p.family);
    setQ('');
    if (d) { setLog((l) => [...l, { q: text, d }]); return; }
    setBusy(true);
    try { const a = await askAdvisor(text.trim(), p.fresh ? p.done?.job : undefined, plan); setLog((l) => [...l, { q: text, a }]); }
    catch (e) { setLog((l) => [...l, { q: text, error: e instanceof Error ? e.message : String(e) }]); } finally { setBusy(false); }
  }
  return (
    <section className={s.section}>
      <h2>궁금한 걸 물어보세요</h2>
      <p className={s.note}>계산 결과와 저장된 세법에서만 찾아 답해요. 근거가 없으면 모른다고 해요. 조건을 말하면 입력을 대신 바꿔 드려요.</p>
      <div aria-live="polite">{log.map((x, i) => (
        <div key={i} className={s.talk}><p className={s.asked}>{x.q}</p>
          {x.error && <p className={s.alert}>{x.error}</p>}
          {x.d && <div><b>이렇게 바꿀게요</b><ul className={s.list}>{x.d.changes.map((c) => <li key={c}>{c}</li>)}</ul>
            {x.used ? <p className={s.note}>바꿨어요. 전략에서 다시 계산해 주세요.</p> : <div className={s.bar}><button type="button" className={s.plain} onClick={() => { const again = draft(x.q, p.family!); if (again) p.edit(again.family); setLog((l) => l.map((y, j) => (j === i ? { ...y, used: true } : y))); }}>조건에 넣기</button></div>}</div>}
          {x.a && <div>
            {x.a.status !== 'answered' && <span className={s.state} data-state="rejected">{x.a.label}</span>}
            <p><b>{x.a.text}</b></p>
            {x.a.ask.length > 0 && <ul className={s.list}>{x.a.ask.map((c) => <li key={c}>{soft(c)}</li>)}</ul>}
            {x.a.rows.length > 0 && <dl className={s.lines}>{x.a.rows.map((r, j) => <div key={j}><dt>{r.name}</dt><dd>{r.value}</dd></div>)}</dl>}
            {x.a.basis.length > 0 && <ul className={s.list}>{x.a.basis.map((c) => <li key={c}>{soft(c)}</li>)}</ul>}
            {x.a.evidence.length > 0 && <details className={s.more}><summary>근거 {x.a.evidence.length}개</summary><ul className={s.list}>{x.a.evidence.map((e, j) => <li key={j}><b>{e.law} {e.article}</b>, {e.effective_from}부터, {e.checked}{e.source_url && <> <a href={e.source_url} target="_blank" rel="noreferrer" style={{ textDecoration: 'underline' }}>출처</a></>}{e.note && (e.rule_id ? <div className={s.note}>{soft(e.note)}</div> : <blockquote className={s.law}>{e.note}</blockquote>)}</li>)}</ul></details>}
          </div>}
        </div>))}</div>
      <div className={s.chips} style={{ marginTop: 16 }}>{tips.map((t) => <button key={t} type="button" className={s.chip} disabled={busy} onClick={() => send(t)}>{t}</button>)}</div>
      <form className={s.bar} style={{ marginTop: 12 }} onSubmit={(e) => { e.preventDefault(); void send(q); }}>
        <label className={s.field} style={{ flex: '1 1 260px' }}>질문<input value={q} maxLength={500} onChange={(e) => setQ(e.target.value)} placeholder="예: 자녀에게 3억 증여하면 세금 얼마?" /></label>
        <button className={s.plain} disabled={busy || q.trim().length < 2}>{busy ? '찾는 중' : '물어보기'}</button></form>
    </section>);
}
