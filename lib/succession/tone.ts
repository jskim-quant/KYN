import { EOK } from './format';
import type { Detail, PlanRow } from './types';

/** 큰 숫자를 말하듯 적는다: 15억 8천만원. 추정치라 천만원에서 반올림하고, 1억 미만만 백만원까지 적는다. */
export function won(v: number): string {
  const sign = v < 0 ? '-' : '';
  const a = Math.abs(v);
  if (a < 1e6) return '0원';
  if (a < 9.95e7) { const m = Math.round(a / 1e6); return m % 10 ? `${sign}${(m * 100).toLocaleString('ko-KR')}만원` : `${sign}${m / 10}천만원`; }
  const t = Math.round(a / 1e7);
  return `${sign}${Math.floor(t / 10).toLocaleString('ko-KR')}억${t % 10 ? ` ${t % 10}천만` : ''}원`;
}

const END: [RegExp, string][] = ([
  ['필요하다', '필요해요'], ['지원하지 않는다', '지원하지 않아요'], ['않는다', '않아요'], ['않았다', '않았어요'], ['않다', '않아요'], ['못한다', '못해요'], ['못했다', '못했어요'], ['없다', '없어요'], ['있다', '있어요'],
  ['빌려준다', '빌려줘요'], ['준다', '줄어요'], ['달라진다', '달라져요'], ['빠진다', '빠져요'], ['다르다', '달라요'], ['모자란다', '모자라요'], ['기다린다', '기다려요'], ['넘긴다', '넘겨요'], ['옮긴다', '옮겨요'], ['남는다', '남아요'], ['받는다', '받아요'],
  ['생긴다', '생겨요'], ['겹친다', '겹쳐요'], ['따른다', '따라요'], ['뺀다', '빼요'], ['뺐다', '뺐어요'], ['쓴다', '써요'], ['썼다', '썼어요'], ['푼다', '풀어요'], ['맞췄다', '맞췄어요'], ['묶었다', '묶었어요'], ['본다', '봐요'], ['크다', '커요'], ['적다', '적어요'], ['많다', '많아요'], ['높다', '높아요'],
  ['붙는다', '붙어요'], ['낸다', '내요'], ['늘어난다', '늘어나요'],
  ['아니다', '아니에요'], ['된다', '돼요'], ['됐다', '됐어요'], ['한다', '해요'], ['했다', '했어요'], ['0이다', '0이에요'],
] as [string, string][]).map(([a, b]) => [new RegExp(`${a}(?=[.:]|$|\\s/)`, 'g'), b]);

/** 계산 서버가 문어체로 보내는 설명을 화면 말투로 바꾼다. 어미만 바꾸고 내용은 그대로 둔다. */
export function soft(text: string): string {
  const out = END.reduce((t, [a, b]) => t.replace(a, b), text);
  return out.replace(/([가-힣])(이)?다(?=[.:]|$|\s\/)/g, (all, c: string, i?: string) => {
    if (i) return `${c}이에요`;
    return (c.charCodeAt(0) - 0xac00) % 28 ? all : `${c}예요`;
  });
}

/** 계산이 가정한 상속 때의 분할과 납부 방법. 법정비율대로 나누고 나눠 내는 것이 기본값이다. */
export function atDeath(c?: PlanRow['config']): { short: string; text: string }[] {
  if (!c) return [];
  const out: { short: string; text: string }[] = [];
  if (c.spouse_share === 'none') out.push({ short: '상속 때 자녀에게 바로 넘기기', text: '배우자는 받지 않고 자녀가 모두 상속받는 것으로 나눠요. 배우자가 살 집과 생활비는 따로 있어야 해요.' });
  if (c.spouse_share === 'deduction_max') out.push({ short: '배우자는 공제 한도까지만 상속', text: '배우자는 세금이 공제되는 한도까지만 상속받고 나머지는 자녀가 받아요.' });
  if (c.bridge_loan) out.push({ short: '상속세는 담보대출로 내기', text: '현금이 모자라면 부동산을 팔기 전에 담보대출부터 받아 상속세를 내요.' });
  if (c.in_kind) out.push({ short: '상속세를 부동산으로 내기', text: '요건이 되면 상속세 일부를 부동산으로 내요(물납). 세무서 허가가 필요하고 거절될 수 있어요.' });
  for (const x of c.sell_after ?? []) out.push({ short: `물려받은 뒤 ${x.name} 팔기`, text: x.years ? `${x.name}: 부모 세대가 살아 있는 동안은 팔지 않고, 물려받은 사람이 ${x.years}년 뒤에 함께 팔아요.` : `${x.name}: 부모 세대가 살아 있는 동안은 팔지 않고, 물려받은 사람들이 6개월 안에 함께 팔아요. 산 값이 상속 때 값으로 바뀌어 양도세가 거의 없고, 판 돈으로 상속세를 내요.` });
  if (!c.installment) out.push({ short: '상속세 한 번에 내기', text: '상속세를 나눠 내지 않고 한 번에 내요.' });
  return out;
}

/** 전략을 한눈에 읽히는 이름으로. 거래 내역이 없으면 원래 이름을 쓴다. */
export function planName(p: PlanRow, detail: Record<string, Detail>, names: Record<string, string>, hold: string): string {
  if (p.id === hold) return '그대로 두기';
  const n = (id: string | null) => (id ? names[id] ?? id : '외부');
  const say: Record<string, [string, string[]]> = {};
  const add = (key: string, text: string, who?: string) => { const x = (say[key] ??= [text, []]); if (who && !x[1].includes(who)) x[1].push(who); };
  const deals = detail[p.id]?.transactions ?? [];
  for (const t of deals) {
    if (t.probability <= 0.005) continue;
    // 공동소유자가 함께 팔면 한 번의 매각이다
    const f = t.kind === 'sell' ? deals.filter((x) => x.kind === 'sell' && x.asset === t.asset && x.year === t.year).reduce((q, x) => q + (x.fraction ?? 0), 0) : t.fraction;
    const part = f && f < 0.995 ? ` ${Math.round(f * 100)}%` : '';
    const what = `${t.asset ? names[t.asset] ?? '' : ''}${part}`;
    switch (t.kind) {
      case 'heir_sell': add(`h${t.asset}`, `물려받은 뒤 ${names[t.asset ?? ''] ?? ''} 팔기`); break;
      case 'corp_gift': add('y', '현금 증여', n(t.to)); break;
      case 'sell': add(`s${t.asset}`, `${what} 팔기`); break;
      case 'gift_asset': case 'burdened_gift': add(`g${what}`, `${what} 증여`, n(t.to)); break;
      case 'gift_cash': add('c', '현금 증여', n(t.to)); break;
      case 'related_sale': add(`r${what}`, `${what} 팔기`, n(t.to)); break;
      case 'family_loan': add('l', '빌려주기', n(t.to)); break;
      case 'contribution': add(`f${t.to}`, `${n(t.to)} 세우기`); break;
      case 'capital_increase': add('i', '법인 증자'); break;
      case 'contribute': add('k', '법인에 현물출자'); break;
      case 'capital_reduction': add('d', '법인 주식 소각'); break;
      case 'merge': add('m', '법인 합치기'); break;
      case 'exchange': add('x', '자산 맞바꾸기'); break;
      case 'borrow': add('b', '담보대출 받기'); break;
      case 'repay': add('p', '대출 갚기'); break;
    }
  }
  const all = Object.values(say).map(([text, who]) => (who.length ? `${who.join('·')}에게 ${text}` : text));
  if (!all.length) return atDeath(p.config).map((x) => x.short).join(', ') || p.name;
  const wait = p.steps.some((x) => x.trigger) ? ' (조건부)' : '';
  return all.slice(0, 3).join(', ') + (all.length > 3 ? ` 외 ${all.length - 3}건` : '') + wait;
}

/** 서버가 붙인 목적 이름을 쉬운 말로 */
export const GOAL: Record<string, string> = {
  '합법적 절세 효과 최대화': '세금을 가장 많이 줄이기', '절세·자산성장 균형': '세금과 자산을 고르게', '보수적 자산보존': '안전하게 지키기',
  '가족법인 활용': '가족법인 쓰기', '법인 없이 개인 중심': '법인 없이 하기', '시장 상황에 따른 조건부 승계': '가격 보고 움직이기',
};
export const plainCase = (x: string) => (x.startsWith('꼬리 의존') ? '모든 자산이 함께 급락' : x.startsWith('조기 상속') ? '예상보다 일찍 상속' : x);
