'use client';
import { useEffect, useState } from 'react';
import type { Asset, Calibration, MarketData, PriceModel, RegionEstimate } from '@/lib/succession/types';
import { calibrate, getMarketData, getRegion, getRegions } from '@/lib/succession/api';
import { soft } from '@/lib/succession/tone';
import Backtest from '@/components/succession/Backtest';
import s from './planner.module.css';

const P = (v: number, d = 1) => `${(v * 100).toFixed(d)}%`;
const MODEL: Record<string, string> = { gbm: '꾸준히 오르내리는 모형', jump: '가끔 크게 꺾이는 모형', mean_reverting: '추세로 되돌아오는 모형' };

/** 공표 통계나 붙여 넣은 실거래 자료로 상승률과 변동성을 추정해 가정에 넣는다 */
export default function PriceData({ a, set }: { a: Asset; set: (x: Partial<Asset>) => void }) {
  const list: [string, string][] = a.kind === 'financial' ? [['kospi', '코스피']] : a.kind === 'land' || a.kind === 'commercial' ? [['land', '전국 땅값']] : [];
  const [which, setWhich] = useState(list[0]?.[0] ?? 'paste');
  const [market, setMarket] = useState<MarketData | null>(null);
  const [mine, setMine] = useState<Calibration | null>(null);
  const [text, setText] = useState('');
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { let on = true; getMarketData().then((x) => on && setMarket(x)).catch((e) => on && setErr(String(e.message ?? e))); return () => { on = false; }; }, []);
  const c = which === 'paste' ? mine : market?.series[which];
  async function read() {
    setBusy(true); setErr('');
    try { setMine(await calibrate(text)); } catch (e) { setMine(null); setErr(soft(e instanceof Error ? e.message : String(e))); } finally { setBusy(false); }
  }
  const best = c?.models[0];
  function use(full: boolean) {
    if (!c || !best) return;
    const base = { ...a.price, mu: +c.mu.toFixed(4), mu_se: +Math.min(0.2, c.mu_se).toFixed(4), source: c.source.name.slice(0, 100) };
    // 전국 평균은 물건 하나보다 덜 움직인다. 이미 더 크게 잡은 변동성은 줄이지 않는다
    const price: PriceModel = full ? { ...base, kind: best.kind, ...Object.fromEntries(Object.entries(best.params).map(([k, v]) => [k, +v.toFixed(4)])), sigma: Math.max(+best.params.sigma.toFixed(4), a.price.sigma) } : { ...base, kind: 'gbm', sigma: +Math.max(c.sigma, a.price.sigma).toFixed(4) };
    set({ price: { ...price, sigma: Math.min(1, price.sigma) } });
  }
  const estate = ['land', 'commercial', 'home'].includes(a.kind);
  return (
    <div>
      {estate && <Region a={a} set={set} />}
      <div className={s.grid}>
        <label className={s.field}>{estate ? '다른 자료로 추정하기' : '어떤 자료로 추정할까요'}<select value={which} onChange={(e) => { setWhich(e.target.value); setErr(''); }}>{list.map(([k, v]) => <option key={k} value={k}>{v}</option>)}<option value="paste">내 자료 붙여 넣기</option></select></label>
      </div>
      {which === 'paste' && <>
        <p className={s.note}>국토교통부 실거래가 표를 제목 줄까지 그대로 붙여 넣거나, ‘연도, 지수’를 한 줄에 하나씩 넣어 주세요. 이어진 8년 이상이 필요하고, 붙여 넣은 내용은 저장하지 않아요.</p>
        <textarea className={s.paste} rows={5} value={text} onChange={(e) => setText(e.target.value)} aria-label="실거래 자료" placeholder={'2015, 100\n2016, 103.2\n2017, 107.1'} />
        <button type="button" className={`${s.plain} ${s.small}`} disabled={busy || text.trim().length < 10} onClick={read}>{busy ? '읽는 중' : '이 자료로 추정하기'}</button>
      </>}
      {err && <p className={s.caution} role="alert">{err}</p>}
      {c && best && <div className={s.estimate}>
        <dl>
          <div><dt>평균 상승률</dt><dd>연 {P(c.mu)}</dd><small>실제 평균은 {P(c.mu_ci[0])}~{P(c.mu_ci[1])}일 수 있어요</small></div>
          <div><dt>변동성</dt><dd>{P(c.sigma)}</dd><small>{c.smoothing > 0.05 ? `지수가 실제보다 매끈한 만큼 ${P(c.sigma_raw)}에서 올렸어요` : `범위 ${P(c.sigma_ci[0])}~${P(c.sigma_ci[1])}`}</small></div>
          <div><dt>잘 맞는 모형</dt><dd>{MODEL[best.kind]}</dd><small>{c.clear_winner ? '다른 모형보다 뚜렷하게 잘 맞아요' : '모형 사이 차이가 크지 않아요'} (AICc)</small></div>
        </dl>
        <Backtest c={c} note={s.note} />
        {c.within_year_sd != null && <p className={s.note}>같은 해 거래끼리도 ㎡당 가격이 {P(c.within_year_sd, 0)}쯤 차이 나요.{c.dropped_years?.length ? ` 거래가 5건보다 적은 해(${c.dropped_years.join(', ')})는 뺐어요.` : ''}</p>}
        <p className={s.note}>{c.years[0]}~{c.years[1]}년, {c.source.url ? <a href={c.source.url} target="_blank" rel="noreferrer">{c.source.source}</a> : c.source.source}. {which === 'land' ? '전국 평균이라 내 땅의 변동은 이보다 커요. ' : ''}{c.source.note ? `${soft(c.source.note).replace(/([^.])$/, '$1.')} ` : ''}과거 평균이지 전망이 아니에요. 지금 변동성이 더 크면 줄이지 않고 그대로 둬요.</p>
        <div className={s.bar}><button type="button" className={`${s.plain} ${s.small}`} onClick={() => use(false)}>상승률·변동성만 쓰기</button>
          {best.kind !== 'gbm' && c.clear_winner && <button type="button" className={`${s.plain} ${s.small}`} onClick={() => use(true)}>{MODEL[best.kind]}까지 쓰기</button>}</div>
      </div>}
    </div>);
}

/** 시도를 고르면 가격, 변동성, 공실률을 공표 통계로 채운다. 자료가 없는 값은 가정이라고 적는다 */
function Region({ a, set }: { a: Asset; set: (x: Partial<Asset>) => void }) {
  const [names, setNames] = useState<string[]>([]);
  const [x, setX] = useState<RegionEstimate | null>(null);
  const [err, setErr] = useState('');
  const fail = (e: unknown) => setErr(soft(e instanceof Error ? e.message : String(e)));
  useEffect(() => { let on = true; getRegions().then((v) => on && setNames(v)).catch((e) => on && fail(e)); return () => { on = false; }; }, []);
  useEffect(() => { let on = true; if (a.region) getRegion(a.region, a.kind).then((v) => on && setX(v)).catch((e) => on && fail(e)); else setX(null); return () => { on = false; }; }, [a.region, a.kind]);
  const used = !!x && a.price.source === x.price.source && a.price.mu === x.price.mu;
  return (
    <>
      <div className={s.grid}><label className={s.field}>어느 지역에 있나요<select value={a.region ?? ''} onChange={(e) => { setErr(''); set({ region: e.target.value || null }); }}><option value="">고르지 않음</option>{names.map((n) => <option key={n}>{n}</option>)}</select></label></div>
      {err && <p className={s.caution} role="alert">{err}</p>}
      {x && <div className={s.estimate}>
        <div className={s.scroll}><table className={s.table}><thead><tr><th>{x.region}</th><th>쓰는 값</th><th>그럴 만한 범위</th></tr></thead>
          <tbody>{x.basis.map((b) => <tr key={b.name}><td>{b.name}<small>{b.confidence === '가정' ? '가정. ' : b.confidence === '낮음' ? '자료가 적어요. ' : ''}{b.source}</small></td><td>{P(b.value)}</td><td>{b.low === b.high ? '-' : `${P(b.low)}~${P(b.high)}`}</td></tr>)}</tbody></table></div>
        <p className={s.note}><a href={x.url} target="_blank" rel="noreferrer">한국부동산원 부동산통계정보</a>의 시도 평균이에요. 동네와 물건마다 다를 수 있어서 상승률은 낮은 쪽을, 변동성은 큰 쪽을 써요. 가장 나빴던 해는 {x.worst.year}년({P(x.worst.change)})이에요.</p>
        <div className={s.bar}><button type="button" className={`${s.primary} ${s.small}`} disabled={used} onClick={() => set({ price: x.price, vacancy: x.vacancy, forced_sale_discount: x.forced_sale_discount })}>{used ? '이 지역 자료를 쓰고 있어요' : '이 지역 자료 쓰기'}</button></div>
      </div>}
    </>);
}
