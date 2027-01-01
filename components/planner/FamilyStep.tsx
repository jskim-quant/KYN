'use client';
import { useEffect, useRef, useState } from 'react';
import type { Asset, Corporation, Family, Holding, Member } from '@/lib/succession/types';
import { EOK, eok } from '@/lib/succession/format';
import { netWorth, removeParty, type Issue } from '@/lib/planner/family';
import GenerationMap from './GenerationMap';
import { FindButton } from './Finder';
import { usePlanner } from './Provider';
import PriceData from './PriceData';
import Recipients from './Recipients';
import s from './planner.module.css';

export function Num({ label, value, onChange, scale = 1, step = 1, optional = false, minus = false }: {
  label: string; value: number | null; onChange: (v: number | null) => void; scale?: number; step?: number; optional?: boolean; minus?: boolean;
}) {
  return (
    <label className={s.field}>{label}
      <input type="number" step={step} inputMode={minus ? undefined : 'decimal'} defaultValue={value == null ? '' : +(value / scale).toFixed(6)} key={`${label}${value}`} placeholder={optional ? '미입력' : undefined}
        onBlur={(e) => {
          const t = e.target.value.trim();
          const v = t === '' ? (optional ? null : 0) : Number(t) * scale;
          const out = v == null ? null : scale >= 1e6 ? Math.round(v) : v;
          if (out !== value) onChange(out);
        }} />
    </label>);
}
const Text = ({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) => (
  <label className={s.field}>{label}<input value={value} onChange={(e) => onChange(e.target.value)} /></label>);
const Pick = ({ label, value, onChange, items }: { label: string; value: string; onChange: (v: string) => void; items: [string, string][] }) => (
  <label className={s.field}>{label}<select value={value} onChange={(e) => onChange(e.target.value)}>{items.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>);
const Check = ({ label, on, set }: { label: string; on: boolean; set: (v: boolean) => void }) => (
  <label className={s.check}><input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} />{label}</label>);

const KINDS: [Asset['kind'], string][] = [['land', '토지'], ['commercial', '상가·건물'], ['home', '주택'], ['financial', '금융자산'], ['business', '사업 (법인 소유)']];
const DETAILS: Record<Asset['kind'], string[]> = {
  land: ['대지', '농지', '임야', '개발 예정지'], commercial: ['상가', '오피스', '공장', '창고', '임대주택'], home: ['아파트', '단독주택', '다세대·연립'],
  financial: ['예금', 'MMF', '주식', '채권', 'ETF', '펀드', '보험계약', '해외자산', '기타 권리'], business: ['제조', '도소매', '서비스', '기타 사업'],
};
const SPEED: [string, string][] = [['0.05', '금방 (급매 5% 할인)'], ['0.15', '보통 (급매 15% 할인)'], ['0.3', '오래 걸림 (급매 30% 할인)']];
const uuid = () => (typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID()
  : 'xxxxxxxx-xxxx-4xxx-8xxx-xxxxxxxxxxxx'.replace(/x/g, () => Math.floor(Math.random() * 16).toString(16)));

export default function FamilyStep() {
  const p = usePlanner();
  const f = p.family!;
  const [open, setOpen] = useState('');
  const [added, setAdded] = useState('');
  const worth = netWorth(f);
  const corps = f.corporations ?? [];
  const parties: [string, string][] = [...f.members, ...corps].map((x) => [x.id, x.name]);
  const name = (id: string) => parties.find(([k]) => k === id)?.[1] ?? '?';
  const toggle = (id: string) => setOpen((o) => (o === id ? '' : id));
  const person = f.members.find((m) => m.id === open);
  const block = p.problems.filter((x) => x.level === 'block');
  const check = p.problems.filter((x) => x.level === 'check');

  const setMember = (id: string, x: Partial<Member>) => p.edit({ ...f, members: f.members.map((m) => (m.id === id ? { ...m, ...x } : m)) });
  function remove(id: string) {
    const out = removeParty(f, id);
    if (typeof out === 'string') { window.alert(out); return; }
    if (!window.confirm(`${name(id)}을(를) 지울까요? 저장하면 되돌릴 수 없어요.`)) return;
    p.edit(out); setOpen('');
  }
  const blank = (x: Partial<Member>): Member => ({
    id: uuid(), name: '새 구성원', birth_year: 1980, sex: 'F', spouse_id: null, parent_ids: [], tax_residency: 'KR', nationality: 'KR',
    cash: 0, net_income: 0, taxable_income: 0, living_expense: 0, marriage_year: null, ...x });
  function add(kind: 'first' | 'spouse' | 'child' | 'parent', of?: Member) {
    let members = [...f.members];
    let n: Member;
    if (kind === 'spouse' && of) {
      n = blank({ name: `${of.name} 배우자`, birth_year: of.birth_year, sex: of.sex === 'M' ? 'F' : 'M', spouse_id: of.id });
      members = members.map((m) => (m.id === of.id ? { ...m, spouse_id: n.id } : m.parent_ids.length === 1 && m.parent_ids[0] === of.id ? { ...m, parent_ids: [of.id, n.id] } : m));
    } else if (kind === 'child' && of) n = blank({ name: `${of.name} 자녀`, birth_year: of.birth_year + 30, parent_ids: [of.id, ...(of.spouse_id ? [of.spouse_id] : [])] });
    else if (kind === 'parent' && of) {
      n = blank({ name: `${of.name} 부모`, birth_year: of.birth_year - 30, spouse_id: of.parent_ids[0] ?? null });
      members = members.map((m) => (m.id === of.id ? { ...m, parent_ids: [...m.parent_ids, n.id] } : m.id === n.spouse_id ? { ...m, spouse_id: n.id } : m));
    } else n = blank({ name: '본인', birth_year: 1965 });
    p.edit({ ...f, members: [...members, n] }); setOpen(n.id); setAdded(n.id);
  }
  function addAsset() {
    const id = uuid();
    p.edit({ ...f, assets: [...f.assets, {
      id, name: '새 자산', kind: 'commercial', market_value: 5 * EOK, tax_value: null, annual_rent: 0, annual_expense: 0, annual_holding_tax: null, loan_rate: 0.045,
      non_business_land: false, no_sale: false, no_transfer: false, price: { kind: 'gbm', mu: 0.03, sigma: 0.1 },
      holdings: [{ owner_id: (person ?? f.members[0]).id, share: 1, acquisition_cost: 5 * EOK, acquisition_year: 2015, loan: 0, deposit: 0 }] }] });
    setOpen(id);
  }
  function addCorp() {
    const id = `c_${Date.now().toString(36)}`;
    const year = f.assumptions.base_year - 5;
    p.edit({ ...f, corporations: [...corps, { id, name: '새 법인', founded_year: year, cash: 0, paid_in: 0.1 * EOK, past_net_income: [0, 0, 0], small_family: true, sme: true,
      shareholders: [{ owner_id: f.members[0].id, share: 1, acquisition_cost: 0.1 * EOK, acquisition_year: year }] }] });
    setOpen(id);
  }

  return (
    <>
      <h1>우리 가족과 자산을 알려 주세요</h1>
      <p className={s.lead}>금액은 억원 단위예요. 한 번만 넣으면 세금과 전략까지 모두 계산해요.</p>
      {p.notes.length > 0 && <div className={s.caution}><b>기존 자료에서 채운 값이에요. 다르면 고쳐 주세요.</b><ul className={s.list}>{p.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        <button type="button" className={s.quiet} onClick={p.clearNotes}>확인했어요</button></div>}

      <section className={s.section}>
        <FamilyName key={p.familyName} />
        <div className={s.head} style={{ marginTop: 32 }}><h2>구성원</h2>{f.members.length > 0 && <p className={s.note}>사람을 누르면 이름을 바꾸고 배우자, 자녀, 부모를 추가할 수 있어요.</p>}</div>
        {f.members.length === 0 ? <div className={s.bar}><button type="button" className={s.primary} onClick={() => add('first')}>나부터 추가하기</button></div>
          : <GenerationMap family={f} worth={worth} selected={person?.id} onPick={toggle} />}
        {person && <PersonEditor key={person.id} isNew={added === person.id} m={person} f={f} set={(x) => setMember(person.id, x)} edit={p.edit} add={(k) => add(k, person)} remove={() => remove(person.id)} close={() => setOpen('')} full={f.members.length >= 12} />}
      </section>

      {f.members.length > 0 && <section className={s.section}>
        <div className={s.head}><h2>자산과 빚</h2><button type="button" className={`${s.plain} ${s.small}`} disabled={f.assets.length >= 15} onClick={addAsset}>자산 추가</button></div>
        <div style={{ marginTop: 12 }}>
          {f.assets.length === 0 && <p className={s.note}>부동산, 예금, 주식을 하나씩 추가해 주세요. 구성원의 현금은 위에서 이름을 눌러 적어요.</p>}
          {f.assets.map((a) => (
            <div key={a.id}>
              <button type="button" className={s.row} aria-expanded={open === a.id} onClick={() => toggle(a.id)}>
                <b>{a.name}</b><span>{eok(a.market_value)}</span>
                <span>{a.holdings.map((h) => `${name(h.owner_id)}${a.holdings.length > 1 ? ` ${Math.round(h.share * 100)}%` : ''}`).join(', ')}{debt(a) > 0 ? `, 빚 ${eok(debt(a))}` : ''}</span>
                <span>{open === a.id ? '닫기' : '고치기'}</span>
              </button>
              {open === a.id && <AssetEditor a={a} f={f} parties={parties} set={(x) => p.edit({ ...f, assets: f.assets.map((q) => (q.id === a.id ? { ...q, ...x } : q)) })}
                remove={() => { if (window.confirm(`${a.name}을(를) 지울까요? 저장하면 되돌릴 수 없어요.`)) { p.edit({ ...f, assets: f.assets.filter((q) => q.id !== a.id) }); setOpen(''); } }} />}
            </div>))}
        </div>
      </section>}

      {f.members.length > 0 && <section className={s.section}>
        <div className={s.head}><h2>가족법인</h2><button type="button" className={`${s.plain} ${s.small}`} disabled={corps.length >= 6} onClick={addCorp}>법인 추가</button></div>
        {corps.length === 0 && <p className={s.note}>이미 있는 법인만 적어요. 새로 세우는 편이 나은지는 전략에서 비교해요.</p>}
        <div style={{ marginTop: 12 }}>
          {corps.map((c) => (
            <div key={c.id}>
              <button type="button" className={s.row} aria-expanded={open === c.id} onClick={() => toggle(c.id)}>
                <b>{c.name}</b><span>{c.founded_year}년 설립</span><span>{c.shareholders.map((h) => `${name(h.owner_id)} ${Math.round(h.share * 100)}%`).join(', ')}</span><span>{open === c.id ? '닫기' : '고치기'}</span>
              </button>
              {open === c.id && <CorpEditor c={c} f={f} parties={parties} edit={p.edit} remove={() => remove(c.id)} />}
            </div>))}
        </div>
      </section>}

      {f.members.length > 1 && <Records f={f} edit={p.edit} parties={parties} />}

      <section className={s.section}>
        <h2>{block.length ? '이것만 채우면 돼요' : '계산할 준비가 됐어요'}</h2>
        {block.length > 0 && <Issues xs={block} />}
        {!block.length && <p className={s.note}>{check.length ? `아래 ${check.length}가지를 확인하면 더 정확해져요.` : '빠진 값이 없어요.'}</p>}
        {check.length > 0 && <Issues xs={check} />}
        <div className={s.bar}>
          {p.dirty && <button type="button" className={s.plain} disabled={p.saving} onClick={() => p.save()}>{p.saving ? '저장 중' : '저장하기'}</button>}
          {!block.length && <FindButton go="/plan" />}
        </div>
      </section>
    </>
  );
}
const debt = (a: Asset) => a.holdings.reduce((x, h) => x + h.loan + h.deposit, 0);
const Issues = ({ xs }: { xs: Issue[] }) => <ul className={s.list}>{xs.map((x) => <li key={x.text}>{x.text}</li>)}</ul>;

function FamilyName() {
  const p = usePlanner();
  const [name, setName] = useState(p.familyName);
  const [said, setSaid] = useState('');
  const send = async () => {
    if (!name.trim()) { setName(p.familyName); return; }
    if (name.trim() !== p.familyName) setSaid((await p.rename(name)) ? '' : '저장하지 못했어요');
  };
  return (
    <label className={`${s.field} ${s.familyName}`}>가족 이름
      <input value={name} maxLength={30} placeholder="예: 우리 가족" enterKeyHint="done" autoComplete="off" onChange={(e) => setName(e.target.value)} onBlur={send}
        onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) e.currentTarget.blur(); }} />
      <span role="status">{said || (p.demo ? '예시라서 저장되지 않아요' : '입력하면 바로 저장돼요')}</span>
    </label>);
}

function PersonEditor({ isNew, m, f, set, edit, add, remove, close, full }: {
  isNew: boolean; m: Member; f: Family; set: (x: Partial<Member>) => void; edit: (f: Family) => void; add: (k: 'spouse' | 'child' | 'parent') => void; remove: () => void; close: () => void; full: boolean;
}) {
  // 휴대폰에서는 입력칸이 지도 아래 화면 밖에 열리므로 그 자리로 옮겨 준다
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (window.matchMedia('(max-width: 760px)').matches) box.current?.scrollIntoView({ block: 'start' }); if (isNew) box.current?.querySelector('input')?.select(); }, [isNew]);
  const others: [string, string][] = [['', '없음'], ...f.members.filter((x) => x.id !== m.id).map((x) => [x.id, x.name] as [string, string])];
  const setSpouse = (id: string) => edit({ ...f, members: f.members.map((x) => {
    if (x.id === m.id) return { ...x, spouse_id: id || null };
    if (x.id === id) return { ...x, spouse_id: m.id };
    return x.spouse_id === m.id || (id && x.spouse_id === id) ? { ...x, spouse_id: null } : x;
  }) });
  const setParent = (k: number, id: string) => { const q = [m.parent_ids[0] ?? '', m.parent_ids[1] ?? '']; q[k] = id; set({ parent_ids: Array.from(new Set(q.filter(Boolean))) }); };
  return (
    <div className={s.editor} ref={box}>
      <div className={s.head}><h3>{m.name}</h3>
        <div className={s.chips}>
          {!m.spouse_id && <button type="button" className={`${s.plain} ${s.small}`} disabled={full} onClick={() => add('spouse')}>배우자 추가</button>}
          <button type="button" className={`${s.plain} ${s.small}`} disabled={full} onClick={() => add('child')}>자녀 추가</button>
          {m.parent_ids.length < 2 && <button type="button" className={`${s.plain} ${s.small}`} disabled={full} onClick={() => add('parent')}>부모 추가</button>}
        </div></div>
      <div className={s.grid}>
        <Text label="이름 또는 가명" value={m.name} onChange={(v) => set({ name: v })} />
        <Num label="출생연도" value={m.birth_year} onChange={(v) => set({ birth_year: v || m.birth_year })} />
        <Pick label="성별 (기대여명에 사용)" value={m.sex} onChange={(v) => set({ sex: v as 'M' | 'F' })} items={[['M', '남성'], ['F', '여성']]} />
        <Num label="현금·예금 (억)" value={m.cash} scale={EOK} step={0.1} onChange={(v) => set({ cash: v ?? 0 })} />
        <Num label="세후 연소득 (억)" value={m.net_income} scale={EOK} step={0.1} onChange={(v) => set({ net_income: v ?? 0 })} />
        <Num label="연 생활비 (억)" value={m.living_expense} scale={EOK} step={0.1} onChange={(v) => set({ living_expense: v ?? 0 })} />
        <Num label="종합소득 과세표준 (억)" value={m.taxable_income} scale={EOK} step={0.1} onChange={(v) => set({ taxable_income: v ?? 0 })} />
        <Pick label="세법상 거주지" value={m.tax_residency} onChange={(v) => set({ tax_residency: v })} items={[['KR', '한국'], ['DE', '독일'], ['US', '미국'], ['OTHER', '기타 해외']]} />
        <Pick label="국적" value={m.nationality} onChange={(v) => set({ nationality: v })} items={[['KR', '한국'], ['DE', '독일'], ['US', '미국'], ['OTHER', '기타']]} />
        <Pick label="배우자" value={m.spouse_id ?? ''} onChange={setSpouse} items={others} />
        <Pick label="부모 1" value={m.parent_ids[0] ?? ''} onChange={(v) => setParent(0, v)} items={others} />
        <Pick label="부모 2" value={m.parent_ids[1] ?? ''} onChange={(v) => setParent(1, v)} items={others} />
        <Num label="혼인(예정) 연도" value={m.marriage_year} optional onChange={(v) => set({ marriage_year: v || null })} />
      </div>
      <div className={s.bar}><button type="button" className={s.plain} onClick={close}>닫기</button>
        <button type="button" className={s.quiet} onClick={remove}>이 구성원 지우기</button></div>
    </div>);
}

function AssetEditor({ a, f, parties, set, remove }: { a: Asset; f: Family; parties: [string, string][]; set: (x: Partial<Asset>) => void; remove: () => void }) {
  const setH = (j: number, x: Partial<Holding>) => set({ holdings: a.holdings.map((h, k) => (k === j ? { ...h, ...x } : h)) });
  const one = a.holdings.length === 1;
  const estate = a.kind === 'land' || a.kind === 'commercial' || a.kind === 'home';
  return (
    <div className={s.editor}>
      <div className={s.grid} style={{ marginTop: 0 }}>
        <Text label="이름" value={a.name} onChange={(v) => set({ name: v })} />
        <Pick label="종류" value={a.kind} onChange={(v) => set({ kind: v as Asset['kind'], non_business_land: v === 'land' && a.non_business_land, resident: true })} items={KINDS} />
        <Pick label="세부 분류" value={a.detail ?? ''} onChange={(v) => set({ detail: v || null })} items={[['', '고르지 않음'], ...DETAILS[a.kind].map((x) => [x, x] as [string, string])]} />
        <Num label="시장가격 (억)" value={a.market_value} scale={EOK} step={0.5} onChange={(v) => set({ market_value: v || a.market_value })} />
        {a.kind !== 'financial' && <Num label="세법상 평가액 (억)" value={a.tax_value} scale={EOK} step={0.5} optional onChange={(v) => set({ tax_value: v || null })} />}
        {a.kind === 'financial' ? <Num label="연 이자·배당 (%)" value={Number(a.income_yield ?? 0)} scale={0.01} step={0.5} onChange={(v) => set({ income_yield: v ?? 0 })} />
          : <Num label={a.kind === 'business' ? '연 영업이익 (억)' : '연 임대수입 (억)'} value={a.annual_rent} scale={EOK} step={0.1} minus={a.kind === 'business'} onChange={(v) => set({ annual_rent: v ?? 0 })} />}
        {estate && <Num label={a.kind === 'home' ? '공시가격 (억)' : '토지 공시지가 합계 (억)'} value={a.official_price ?? null} scale={EOK} step={0.5} optional onChange={(v) => set({ official_price: v || null })} />}
        {a.kind === 'commercial' && <Num label="건물 시가표준액 (억)" value={a.official_building ?? null} scale={EOK} step={0.5} optional onChange={(v) => set({ official_building: v || null })} />}
        {estate && <Num label="연 보유세 (억, 알면 입력)" value={a.annual_holding_tax} scale={EOK} step={0.01} optional onChange={(v) => set({ annual_holding_tax: v })} />}
      </div>
      {estate && a.annual_holding_tax == null && <p className={s.note}>{a.official_price || a.official_building ? '공시가격으로 재산세와 종합부동산세를 해마다 계산해요.' : '보유세를 모르면 비워 두고 공시가격만 넣으세요. 재산세와 종합부동산세를 대신 계산해요.'}</p>}
      {a.kind === 'home' && <>
        <div style={{ marginTop: 8, display: 'flex', flexWrap: 'wrap', columnGap: 24 }}><Check label="소유자가 살고 있어요" on={a.resident !== false} set={(v) => set({ resident: v })} />
          <Check label="조정대상지역이에요" on={!!a.regulated_area} set={(v) => set({ regulated_area: v })} /></div>
        <div className={s.grid}>
          <Num label="지금까지 산 햇수" value={a.resided_years ?? 0} onChange={(v) => set({ resided_years: Math.max(0, Math.round(v ?? 0)) })} />
          <Pick label="10년 넘게 함께 산 무주택 자녀" value={a.cohabit_heir ?? ''} onChange={(v) => set({ cohabit_heir: v || null, cohabit_since: v ? a.cohabit_since ?? f.assumptions.base_year - 10 : null })} items={[['', '없음'], ...f.members.filter((m) => m.parent_ids.some((q) => a.holdings.some((h) => h.owner_id === q))).map((m) => [m.id, m.name] as [string, string])]} />
          {a.cohabit_heir && <Num label="함께 살기 시작한 해 (성인이 된 뒤)" value={a.cohabit_since ?? null} onChange={(v) => set({ cohabit_since: v || null })} />}
        </div></>}
      {a.holdings.some((h) => f.members.some((m) => m.id === h.owner_id)) && a.kind !== 'business' && <div className={s.group}>
        <h3>누가 받을 수 있나요?</h3><p className={s.note}>색이 있는 사람만 생전에 받을 수 있어요. 전략 화면에서도 바꿀 수 있어요.</p>
        <div style={{ marginTop: 8 }}><Recipients a={a} f={f} set={set} /></div></div>}
      {estate && a.holdings.some((h) => (f.corporations ?? []).some((c) => c.id === h.owner_id)) && <Check label="법인이 사업에 직접 쓰는 부동산이에요 (가업상속공제 대상)" on={!!a.business_use} set={(v) => set({ business_use: v })} />}
      {a.kind === 'land' && <div style={{ marginTop: 8 }}><Check label="비사업용 토지 (양도세가 무거워져요)" on={a.non_business_land} set={(v) => set({ non_business_land: v })} /></div>}
      {a.holdings.map((h, j) => (
        <div key={`${h.owner_id}${j}`} className={s.group}>
          <div className={s.head}><h3>{one ? '소유자와 취득' : `소유자 ${j + 1}`}</h3>{!one && <button type="button" className={s.quiet} onClick={() => set({ holdings: a.holdings.filter((_, k) => k !== j) })}>빼기</button>}</div>
          <div className={s.grid}>
            <Pick label="소유자" value={h.owner_id} onChange={(v) => setH(j, { owner_id: v })} items={parties} />
            {!one && <Num label="지분 (%)" value={h.share} scale={0.01} step={5} onChange={(v) => setH(j, { share: v ?? 0 })} />}
            <Num label={one ? '취득가 (억)' : '이 지분의 취득가 (억)'} value={h.acquisition_cost} scale={EOK} step={0.5} onChange={(v) => setH(j, { acquisition_cost: v ?? 0 })} />
            <Num label="취득연도" value={h.acquisition_year} onChange={(v) => setH(j, { acquisition_year: v || h.acquisition_year })} />
            {a.kind !== 'financial' && <Num label="담보대출 (억)" value={h.loan} scale={EOK} step={0.5} onChange={(v) => setH(j, { loan: v ?? 0 })} />}
            {estate && <Num label="임대보증금 (억)" value={h.deposit} scale={EOK} step={0.1} onChange={(v) => setH(j, { deposit: v ?? 0 })} />}
          </div>
        </div>))}
      <div className={s.bar}>
        {a.kind !== 'business' && a.holdings.length < parties.length && <button type="button" className={`${s.plain} ${s.small}`} onClick={() => {
          const free = parties.find(([id]) => !a.holdings.some((h) => h.owner_id === id))!;
          const last = a.holdings[a.holdings.length - 1];
          const half = Math.round(last.share * 50) / 100;
          set({ holdings: [...a.holdings.slice(0, -1), { ...last, share: +(last.share - half).toFixed(4) }, { owner_id: free[0], share: half, acquisition_cost: 0, acquisition_year: last.acquisition_year, loan: 0, deposit: 0 }] });
        }}>공동소유자 추가</button>}
      </div>
      <details className={s.more}>
        <summary>가격 가정과 비용</summary>
        <p className={s.note}>상승률은 전망이 아니라 비교를 위한 가정이에요.</p>
        <div className={s.grid}>
          <Num label="연 상승률 (%)" value={a.price.mu} scale={0.01} step={0.5} minus onChange={(v) => set({ price: { ...a.price, mu: v ?? 0 } })} />
          <Num label="연 변동성 (%)" value={a.price.sigma} scale={0.01} step={1} onChange={(v) => set({ price: { ...a.price, sigma: v ?? 0 } })} />
          <Pick label="가격이 움직이는 방식" value={a.price.kind} onChange={(v) => set({ price: { ...a.price, kind: v as Asset['price']['kind'], ...(v === 'jump' && !a.price.jump_intensity ? { jump_intensity: 0.05, jump_mean: -0.1, jump_sd: 0.15 } : {}) } })} items={[['gbm', '꾸준히 오르내림'], ['jump', '가끔 크게 꺾임'], ['mean_reverting', '추세로 되돌아옴']]} />
          {a.price.kind === 'jump' && <Num label="급변이 오는 횟수 (100년에)" value={a.price.jump_intensity ?? 0} scale={0.01} step={1} onChange={(v) => set({ price: { ...a.price, jump_intensity: Math.min(5, Math.max(0, v ?? 0)) } })} />}
          {a.price.kind === 'jump' && <Num label="급변 때 평균 변화 (로그 %)" value={a.price.jump_mean ?? 0} scale={0.01} step={5} minus onChange={(v) => set({ price: { ...a.price, jump_mean: Math.min(2, Math.max(-2, v ?? 0)) } })} />}
          {a.price.kind === 'mean_reverting' && <Num label="되돌아오는 속도 (κ)" value={a.price.kappa ?? 0.2} step={0.1} onChange={(v) => set({ price: { ...a.price, kappa: Math.min(5, Math.max(0, v ?? 0)) } })} />}
          <Num label="상승률이 틀릴 수 있는 폭 (%p)" value={a.price.mu_se ?? 0} scale={0.01} step={0.5} onChange={(v) => set({ price: { ...a.price, mu_se: Math.min(0.2, Math.max(0, v ?? 0)) } })} />
          {estate && <Num label="지금 가격이 틀릴 수 있는 폭 (%)" value={a.price.value_se ?? 0} scale={0.01} step={5} onChange={(v) => set({ price: { ...a.price, value_se: Math.min(0.5, Math.max(0, v ?? 0)) } })} />}
          <Num label="연 유지비 (억)" value={a.annual_expense} scale={EOK} step={0.01} onChange={(v) => set({ annual_expense: v ?? 0 })} />
          <Num label="대출금리 (%)" value={a.loan_rate} scale={0.01} step={0.1} onChange={(v) => set({ loan_rate: v ?? 0 })} />
          {estate && <Pick label="얼마나 빨리 팔리나요" value={String(a.forced_sale_discount ?? 0.15)} onChange={(v) => set({ forced_sale_discount: Number(v) })} items={SPEED.some(([k]) => k === String(a.forced_sale_discount ?? 0.15)) ? SPEED : [...SPEED, [String(a.forced_sale_discount), `직접 정한 값 (급매 ${Math.round(Number(a.forced_sale_discount) * 100)}% 할인)`]]} />}
          <Num label="팔 때 비용 (%)" value={Number(a.selling_cost ?? 0.01)} scale={0.01} step={0.1} onChange={(v) => set({ selling_cost: v ?? 0 })} />
        </div>
      </details>
      {a.kind !== 'business' && <Lazy title="실제 자료로 상승률 추정하기"><PriceData a={a} set={set} /></Lazy>}
      <details className={s.more}>
        <summary>가격 근거와 개발계획</summary>
        <p className={s.note}>감정평가액은 기록만 해요. 상속세와 증여세에 쓰려면 위의 세법상 평가액에 직접 넣어 주세요.</p>
        <div className={s.grid}>
          {(a.kind === 'land' || a.kind === 'commercial') && <Pick label="재산세 토지 구분" value={a.land_tax ?? ''} onChange={(v) => set({ land_tax: (v || null) as Asset['land_tax'] })} items={[['', '자동'], ['aggregate', '종합합산 (나대지 등)'], ['separate', '별도합산 (사업용 건물의 땅)'], ['farm', '분리과세 농지·임야'], ['other', '분리과세 공장용지 등']]} />}
          <Num label="감정평가액 (억)" value={a.appraisal_value ?? null} scale={EOK} step={0.5} optional onChange={(v) => set({ appraisal_value: v || null })} />
          <label className={s.field}>시장가격을 확인한 날<input type="date" value={a.valuation_date ?? ''} onChange={(e) => set({ valuation_date: e.target.value || null })} /></label>
          <Text label="가격 출처" value={a.price_source ?? ''} onChange={(v) => set({ price_source: v.slice(0, 100) })} />
        </div>
        {estate && <div style={{ marginTop: 12 }}><Check label="개발계획이 있어요" on={!!a.development} set={(v) => set({ development: v ? { year: new Date().getFullYear() + 5, uplift: 0.3, probability: 0.5 } : null })} /></div>}
        {a.development && <div className={s.grid}>
          <Num label="완료 예상 연도" value={a.development.year} onChange={(v) => set({ development: { ...a.development!, year: v || a.development!.year } })} />
          <Num label="완료되면 가격 변화 (%)" value={a.development.uplift} scale={0.01} step={5} minus onChange={(v) => set({ development: { ...a.development!, uplift: v ?? 0 } })} />
          <Num label="그해에 완료될 확률 (%)" value={a.development.probability} scale={0.01} step={5} onChange={(v) => set({ development: { ...a.development!, probability: Math.min(1, Math.max(0, v ?? 0)) } })} />
        </div>}
      </details>
      <button type="button" className={s.quiet} onClick={remove}>이 자산 지우기</button>
    </div>);
}

/** 펼칠 때만 안쪽을 그린다 */
function Lazy({ title, children }: { title: string; children: React.ReactNode }) {
  const [on, setOn] = useState(false);
  return <details className={s.more} onToggle={(e) => setOn(e.currentTarget.open)}><summary>{title}</summary>{on && children}</details>;
}

function CorpEditor({ c, f, parties, edit, remove }: { c: Corporation; f: Family; parties: [string, string][]; edit: (f: Family) => void; remove: () => void }) {
  const set = (x: Partial<Corporation>) => edit({ ...f, corporations: (f.corporations ?? []).map((q) => (q.id === c.id ? { ...q, ...x } : q)) });
  const setS = (j: number, x: Partial<Corporation['shareholders'][number]>) => set({ shareholders: c.shareholders.map((h, k) => (k === j ? { ...h, ...x } : h)) });
  const holders = parties.filter(([id]) => id !== c.id);
  const loans = f.family_loans.map((l, i) => ({ l, i })).filter(({ l }) => l.borrower_id === c.id);
  const setLoan = (i: number, x: Partial<Family['family_loans'][number]>) => edit({ ...f, family_loans: f.family_loans.map((l, k) => (k === i ? { ...l, ...x } : l)) });
  return (
    <div className={s.editor}>
      <p className={s.note} style={{ marginTop: 0 }}>법인이 가진 부동산과 사업은 위 &lsquo;자산과 빚&rsquo;에서 소유자를 이 법인으로 골라요.</p>
      <div className={s.grid}>
        <Text label="이름" value={c.name} onChange={(v) => set({ name: v })} />
        <Num label="설립연도" value={c.founded_year} onChange={(v) => set({ founded_year: v || c.founded_year })} />
        <Num label="법인 현금 (억)" value={c.cash} scale={EOK} step={0.1} onChange={(v) => set({ cash: v ?? 0 })} />
        <Num label="납입자본금 (억)" value={c.paid_in} scale={EOK} step={0.1} onChange={(v) => set({ paid_in: v || c.paid_in })} />
        {['작년 순손익 (억)', '2년 전 순손익 (억)', '3년 전 순손익 (억)'].map((t, k) => <Num key={t} label={t} value={c.past_net_income[k]} scale={EOK} step={0.1} minus
          onChange={(v) => set({ past_net_income: c.past_net_income.map((q, j) => (j === k ? v ?? 0 : q)) })} />)}
      </div>
      <div className={s.bar} style={{ marginTop: 8 }}>
        <Check label="부동산임대·투자가 주업인 소규모 법인" on={c.small_family} set={(v) => set({ small_family: v })} />
        <Check label="중소기업" on={c.sme} set={(v) => set({ sme: v })} />
      </div>
      <div className={s.group}>
        <Check label="부모가 직접 경영해 온 회사예요 (가업상속공제 따져 보기)" on={!!c.succession} set={(v) => set({ succession: v ? { founder_id: f.members.find((m) => f.members.some((x) => x.parent_ids.includes(m.id)))?.id ?? f.members[0].id, start_year: c.founded_year, heir_id: f.members.find((m) => m.parent_ids.length)?.id ?? f.members[0].id, heir_since: f.assumptions.base_year - 2, qualified: false } : null })} />
        {c.succession && <><div className={s.grid}>
          <Pick label="경영한 부모" value={c.succession.founder_id} onChange={(v) => set({ succession: { ...c.succession!, founder_id: v } })} items={f.members.map((m) => [m.id, m.name])} />
          <Num label="경영을 시작한 해" value={c.succession.start_year} onChange={(v) => set({ succession: { ...c.succession!, start_year: v || c.succession!.start_year } })} />
          <Pick label="물려받을 자녀" value={c.succession.heir_id} onChange={(v) => set({ succession: { ...c.succession!, heir_id: v } })} items={f.members.map((m) => [m.id, m.name])} />
          <Num label="자녀가 회사에서 일하기 시작한 해" value={c.succession.heir_since} onChange={(v) => set({ succession: { ...c.succession!, heir_since: v || c.succession!.heir_since } })} />
        </div>
        <Check label="대상 업종이고 전문기술 심사를 통과할 수 있어요" on={c.succession.qualified} set={(v) => set({ succession: { ...c.succession!, qualified: v } })} />
        <p className={s.note}>2027년 7월부터는 20년 넘게 경영해야 하고, 한도는 경영한 햇수마다 20억원이에요. 받은 뒤 10년 이상 사업과 고용을 지켜야 해요.</p></>}
      </div>
      {c.shareholders.map((h, j) => (
        <div key={`${h.owner_id}${j}`} className={s.group}>
          <div className={s.head}><h3>주주 {j + 1}</h3>{c.shareholders.length > 1 && <button type="button" className={s.quiet} onClick={() => set({ shareholders: c.shareholders.filter((_, k) => k !== j) })}>빼기</button>}</div>
          <div className={s.grid}>
            <Pick label="주주" value={h.owner_id} onChange={(v) => setS(j, { owner_id: v })} items={holders} />
            <Num label="지분 (%)" value={h.share} scale={0.01} step={5} onChange={(v) => setS(j, { share: v ?? 0 })} />
            <Num label="취득가 (억)" value={h.acquisition_cost} scale={EOK} step={0.1} onChange={(v) => setS(j, { acquisition_cost: v ?? 0 })} />
            <Num label="취득연도" value={h.acquisition_year} onChange={(v) => setS(j, { acquisition_year: v || h.acquisition_year })} />
          </div>
        </div>))}
      {loans.map(({ l, i }) => (
        <div key={i} className={s.group}>
          <div className={s.head}><h3>가족이 법인에 빌려준 돈</h3><button type="button" className={s.quiet} onClick={() => edit({ ...f, family_loans: f.family_loans.filter((_, k) => k !== i) })}>빼기</button></div>
          <div className={s.grid}><Pick label="빌려준 사람" value={l.lender_id} onChange={(v) => setLoan(i, { lender_id: v })} items={f.members.map((m) => [m.id, m.name])} />
            <Num label="남은 금액 (억)" value={l.principal} scale={EOK} step={0.1} onChange={(v) => setLoan(i, { principal: v || l.principal })} /></div>
        </div>))}
      <div className={s.bar}>
        <button type="button" className={`${s.plain} ${s.small}`} disabled={c.shareholders.length >= holders.length} onClick={() => {
          const free = holders.find(([id]) => !c.shareholders.some((h) => h.owner_id === id));
          const last = c.shareholders[c.shareholders.length - 1];
          const half = Math.round(last.share * 50) / 100;
          if (free) set({ shareholders: [...c.shareholders.slice(0, -1), { ...last, share: +(last.share - half).toFixed(4) }, { owner_id: free[0], share: half, acquisition_cost: 0, acquisition_year: c.founded_year }] });
        }}>주주 추가</button>
        <button type="button" className={`${s.plain} ${s.small}`} onClick={() => edit({ ...f, family_loans: [...f.family_loans, { lender_id: f.members[0].id, borrower_id: c.id, principal: EOK }] })}>빌려준 돈 추가</button>
      </div>
      <button type="button" className={s.quiet} style={{ marginTop: 8 }} onClick={remove}>이 법인 지우기</button>
    </div>);
}

function Records({ f, edit, parties }: { f: Family; edit: (f: Family) => void; parties: [string, string][] }) {
  const people = f.members.map((m) => [m.id, m.name] as [string, string]);
  const base = f.assumptions.base_year;
  const setG = (i: number, x: Partial<Family['prior_gifts'][number]>) => edit({ ...f, prior_gifts: f.prior_gifts.map((g, k) => (k === i ? { ...g, ...x } : g)) });
  const setL = (i: number, x: Partial<Family['family_loans'][number]>) => edit({ ...f, family_loans: f.family_loans.map((l, k) => (k === i ? { ...l, ...x } : l)) });
  const ids = people.map(([id]) => id);
  const personal = f.family_loans.map((l, i) => ({ l, i })).filter(({ l }) => ids.includes(l.borrower_id));
  return (
    <section className={s.section}>
      <div className={s.head}><h2>이미 주고받은 것</h2>
        <div className={s.chips}>
          <button type="button" className={`${s.plain} ${s.small}`} onClick={() => edit({ ...f, prior_gifts: [...f.prior_gifts, { donor_id: ids[0], donee_id: ids[ids.length - 1], year: base - 3, amount: EOK / 2 }] })}>증여 추가</button>
          <button type="button" className={`${s.plain} ${s.small}`} onClick={() => edit({ ...f, family_loans: [...f.family_loans, { lender_id: ids[0], borrower_id: ids[ids.length - 1], principal: EOK }] })}>빌려준 돈 추가</button>
        </div></div>
      <p className={s.note}>최근 10년 증여는 앞으로의 증여세와 상속세에 합쳐져요. 빠뜨리면 세금이 적게 나와요.</p>
      {f.prior_gifts.map((g, i) => (
        <div key={`g${i}`} className={s.group}><div className={s.head}><h3>증여</h3><button type="button" className={s.quiet} onClick={() => edit({ ...f, prior_gifts: f.prior_gifts.filter((_, k) => k !== i) })}>빼기</button></div>
          <div className={s.grid}><Pick label="준 사람" value={g.donor_id} onChange={(v) => setG(i, { donor_id: v })} items={people} /><Pick label="받은 사람" value={g.donee_id} onChange={(v) => setG(i, { donee_id: v })} items={people} />
            <Num label="연도" value={g.year} onChange={(v) => setG(i, { year: v || g.year })} /><Num label="금액 (억)" value={g.amount} scale={EOK} step={0.1} onChange={(v) => setG(i, { amount: v || g.amount })} /></div></div>))}
      {personal.map(({ l, i }) => (
        <div key={`l${i}`} className={s.group}><div className={s.head}><h3>빌려준 돈</h3><button type="button" className={s.quiet} onClick={() => edit({ ...f, family_loans: f.family_loans.filter((_, k) => k !== i) })}>빼기</button></div>
          <div className={s.grid}><Pick label="빌려준 사람" value={l.lender_id} onChange={(v) => setL(i, { lender_id: v })} items={people} /><Pick label="빌린 사람" value={l.borrower_id} onChange={(v) => setL(i, { borrower_id: v })} items={parties} />
            <Num label="남은 금액 (억)" value={l.principal} scale={EOK} step={0.1} onChange={(v) => setL(i, { principal: v || l.principal })} /></div></div>))}
    </section>);
}
