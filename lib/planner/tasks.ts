import type { Transaction } from '@/lib/succession/types';
import type { Filing, Selection } from './types';

export interface Due { tax: string; amount: number; who: string; rule: string; date?: string }
export interface Task { key: string; year: number; title: string; amount: number; dues: Due[]; prepare: string[]; conditional: boolean; probability: number; tx: Transaction }

const PREPARE: Record<string, string[]> = {
  gift_asset: ['시가를 증명할 감정평가 또는 최근 거래가', '증여계약서', '소유권 이전 등기'],
  burdened_gift: ['시가를 증명할 감정평가 또는 최근 거래가', '채무 인수를 적은 증여계약서', '은행의 채무자 변경 승낙', '받는 사람이 빚을 갚을 수 있다는 소득 자료'],
  gift_cash: ['계좌이체 기록', '증여계약서'],
  corp_gift: ['증여계약서와 이사회 의사록', '법인 계좌로 이체한 기록', '법인세 신고 때 자산수증이익으로 넣기', '주주별 이익이 1년에 1억원 아래인지 계산한 표'],
  heir_sell: ['상속재산 평가액을 정한 자료(감정평가나 매매계약서)', '상속등기', '공동상속인 전원의 매매 동의'],
  sell: ['매매계약서', '취득 때 계약서와 필요경비 영수증'],
  related_sale: ['시가를 증명할 감정평가', '매매계약서', '실제 대금 이체 기록과 자금출처'],
  exchange: ['두 자산의 감정평가', '교환계약서'],
  family_loan: ['차용증(금액, 이자, 만기, 상환 방법)', '이자와 원금을 실제로 이체한 기록'],
  contribution: ['정관과 주주명부', '출자자별 자금출처 자료', '법인 설립 등기'],
  capital_increase: ['비상장주식 평가서', '이사회 또는 주주총회 의사록', '납입 자금출처 자료', '자본금 변경 등기'],
  contribute: ['비상장주식 평가서', '감정인 또는 검사인 조사', '현물출자 계약서'],
  capital_reduction: ['비상장주식 평가서', '주주총회 특별결의', '채권자 보호 공고'],
  merge: ['두 법인의 주식 평가서', '합병계약서와 주주총회 특별결의', '채권자 보호 공고', '적격합병 요건 검토서'],
  borrow: ['담보대출 약정서', '이자 상환 계획'],
  repay: ['대출 상환 확인서', '근저당 말소 또는 감액 등기'],
  invest: ['투자 원칙과 계좌'],
};

const eom = (y: number, m: number) => new Date(Date.UTC(y, m + 1, 0));
const iso = (d: Date) => d.toISOString().slice(0, 10);
/** 거래한 달의 말일부터 n개월. 말일에서 세므로 n개월 뒤 달의 말일이 된다. */
export const monthsAfterMonthEnd = (date: string, n: number) => { const [y, m] = date.split('-').map(Number); return iso(eom(y, m - 1 + n)); };
export const monthsAfterHalfEnd = (date: string, n: number) => { const [y, m] = date.split('-').map(Number); return iso(eom(y, (m <= 6 ? 5 : 11) + n)); };
export const daysAfter = (date: string, n: number) => iso(new Date(Date.parse(`${date}T00:00:00Z`) + n * 864e5));

export function dues(t: Transaction, names: Record<string, string>, f: Filing, date?: string): Due[] {
  const out: Due[] = [];
  const nm = (id: string | null) => (id ? names[id] ?? id : '');
  const share = !!t.asset?.endsWith('_EQ');
  const free = ['gift_asset', 'burdened_gift'].includes(t.kind);
  const add = (tax: string, amount: number | undefined, who: string, rule: string, due?: string) => {
    if ((amount ?? 0) >= 5e4) out.push({ tax, amount: amount!, who, rule, date: due });
  };
  const m = (n: number) => (date ? monthsAfterMonthEnd(date, n) : undefined);
  add('증여세', t.gift_tax, free || t.kind === 'gift_cash' ? nm(t.to) : '이익을 받은 주주', `증여한 달 말일부터 ${f.gift_months}개월`, m(f.gift_months));
  if (t.kind !== 'merge') {
    if (share) add('주식 양도세', t.cgt, nm(t.from), `거래한 반기 말일부터 ${f.share_cgt_months_after_half}개월`, date && monthsAfterHalfEnd(date, f.share_cgt_months_after_half));
    else if (t.kind === 'burdened_gift') add('양도세(넘긴 빚 부분)', t.cgt, nm(t.from), `증여한 달 말일부터 ${f.cgt_burdened_gift_months}개월`, m(f.cgt_burdened_gift_months));
    else add('양도세', t.cgt, t.kind === 'heir_sell' ? '상속받은 사람' : nm(t.from), `양도한 달 말일부터 ${f.cgt_months}개월`, m(f.cgt_months));
  } else add('합병 양도차익 법인세', t.cgt, nm(t.to), '법인세 신고 때 함께');
  add('취득세', t.acquisition_tax, nm(t.to), free ? `증여받은 달 말일부터 ${f.acquisition_gift_months}개월` : `취득한 날부터 ${f.acquisition_paid_days}일`,
    free ? m(f.acquisition_gift_months) : date && daysAfter(date, f.acquisition_paid_days));
  if (t.kind === 'corp_gift') add('법인세', t.income_tax, nm(t.to), '법인세 신고 때 함께');
  else add('의제배당 소득세', t.income_tax, '주주', '종합소득세 신고 때 함께');
  return out;
}

const VERB: Record<string, string> = {
  gift_asset: '증여', burdened_gift: '빚과 함께 증여', gift_cash: '현금 증여', corp_gift: '현금 증여', heir_sell: '매각', sell: '매각', related_sale: '매매', exchange: '교환', family_loan: '빌려주기', contribution: '출자',
  capital_increase: '증자 납입', contribute: '현물출자', capital_reduction: '주식 소각', merge: '합병', borrow: '담보대출', repay: '대출 상환', invest: '금융투자',
};
/** 받침에 맞는 조사. 한글이 아니면 받침이 없는 것으로 본다. */
export function josa(word: string, pair: '이/가' | '을/를' | '은/는'): string {
  const c = word.charCodeAt(word.length - 1) - 0xac00;
  const digit = '013678'.includes(word.slice(-1));
  const closed = c >= 0 && c < 11172 ? c % 28 > 0 : digit;
  const [a, b] = pair.split('/');
  return word + (closed ? a : b);
}

export function title(t: Transaction, names: Record<string, string>): string {
  const n = (id: string | null) => (id ? names[id] ?? id : '외부');
  const plain = ['merge', 'capital_increase', 'capital_reduction', 'contribution', 'gift_cash', 'corp_gift', 'family_loan', 'invest'].includes(t.kind);
  if (t.kind === 'heir_sell') return `물려받은 뒤 ${names[t.asset ?? ''] ?? ''} 매각`;
  if (t.kind === 'sell' && t.fraction && t.fraction < 0.995) return `${n(t.from)} ${names[t.asset ?? ''] ?? ''} 매각 (공동소유자와 함께)`;
  const part = ['gift_asset', 'burdened_gift', 'related_sale'].includes(t.kind) && t.fraction && t.fraction < 0.995 ? `${Math.round(t.fraction * 100)}% 지분 ` : '';
  const what = t.asset && !plain ? `${names[t.asset] ?? t.asset} ${part}` : '';
  const how = VERB[t.kind] ?? t.kind;
  if (t.kind === 'sell' || t.kind === 'borrow' || t.kind === 'repay' || t.kind === 'invest') return `${n(t.from)} ${what}${how}`;
  if (t.kind === 'merge') return `${josa(n(t.from), '을/를')} ${n(t.to)}에 합병`;
  return `${josa(n(t.from), '이/가')} ${n(t.to)}에게 ${what}${how}`;
}

/** 계획에 들어 있는 거래를 할 일로 바꾼다. 조건부 거래는 해마다 나뉘어 기록되므로 하나로 묶는다. */
export function tasks(s: Selection): Task[] {
  const conditional = s.plan.steps.some((x) => x.trigger);
  const out: Task[] = [];
  s.transactions.forEach((t) => {
    if (t.probability <= 0.005) return;
    const waits = (conditional && t.probability < 0.98) || t.kind === 'heir_sell';
    const base = `${t.kind}:${t.from}:${t.to}:${t.asset}${waits ? '' : `:${t.year}`}`;
    const same = out.find((x) => x.key === base && x.conditional && waits);
    if (same) { same.probability = Math.min(1, same.probability + t.probability); return; }
    const key = out.some((x) => x.key === base) ? `${base}#${out.length}` : base;
    out.push({
      key, year: t.year, title: title(t, s.names), amount: t.market_value ?? t.cash ?? 0, dues: dues(t, s.names, s.filing, s.progress[key]?.date),
      prepare: PREPARE[t.kind] ?? [], conditional: waits, probability: t.probability, tx: t,
    });
  });
  return out.sort((a, b) => Number(a.conditional) - Number(b.conditional) || a.year - b.year);
}
