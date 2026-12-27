import { won } from './tone';

export interface Line { label: string; value: string; law?: string; strong?: boolean }
const TABLE: [number, number][] = [[0, 0.1], [1e8, 0.2], [5e8, 0.3], [1e9, 0.4], [3e9, 0.5]];
/** 상속·증여세 과세표준이 닿는 가장 높은 세율 */
export const topRate = (base: number) => (base <= 0 ? 0 : TABLE.filter(([lo]) => base > lo).pop()![1]);
const rate = (v: number) => `${Math.round(v * 1000) / 10}%`;

/** 서버가 보낸 중간값을 위에서 아래로 읽는 계산서로 바꾼다. 0인 항목은 적지 않는다. */
export function taxLines(kind: string, r: Record<string, number>): Line[] {
  const out: Line[] = [];
  const add = (label: string, v: number | undefined, law?: string, minus = false) => { if (Math.abs(v ?? 0) >= 1e4) out.push({ label, value: won(minus ? -v! : v!), law }); };
  const total = (label: string, v: number) => out.push({ label, value: won(v), strong: true });
  if (kind === 'inheritance') {
    add('상속재산에서 빚을 뺀 금액', r.estate); add('10년(5년) 안에 미리 증여한 재산', r.prior, '상증세법 제13조');
    add('일괄공제 또는 기초·인적공제', r.personal, '제18조, 제20조, 제21조', true); add('배우자공제', r.spouse, '제19조', true); add('금융재산공제', r.financial, '제22조', true);
    add('가업상속공제', r.business, '제18조의2', true); add('동거주택공제', r.cohabit, '제23조의2', true);
    const sum = r.personal + r.spouse + r.financial + r.business + r.cohabit;
    if (sum - r.deduction > 1e4) add('공제 한도를 넘어 받지 못한 금액', sum - r.deduction, '제24조');
    total('세금을 매기는 금액 (과세표준)', r.base);
    if (r.base > 0) out.push({ label: '적용되는 가장 높은 세율', value: rate(topRate(r.base)), law: '제26조' });
    add('산출세액', r.gross); add('이미 낸 증여세와 단기재상속 공제', r.credit, '제28조, 제30조', true); total('낼 상속세 (신고공제 3% 뒤)', r.tax);
  } else if (kind === 'gift') {
    add('증여한 금액', r.value); add('증여재산공제', r.deduction, '상증세법 제53조', true); add('10년 안에 먼저 받은 증여', r.prior, '제47조');
    total('세금을 매기는 금액 (과세표준)', r.base);
    if (r.base > 0) out.push({ label: '적용되는 가장 높은 세율', value: rate(topRate(r.base)), law: '제56조' });
    add('산출세액', r.gross); add('먼저 받은 증여의 세금', r.prior_tax, '제58조', true); add('손자녀에게 바로 줄 때 더 내는 세금', r.skip, '제57조'); total('낼 증여세 (신고공제 3% 뒤)', r.tax);
  } else {
    add('판 가격에서 산 가격과 비용을 뺀 이익', r.gain); add('1주택 비과세', r.exempt, '소득세법 제89조', true); add('오래 가지고 있거나 산 데 대한 공제', r.relief, '제95조', true);
    add('기본공제', r.basic, '제103조', true); total('세금을 매기는 금액 (과세표준)', r.base);
    add('같은 해에 먼저 판 것과 합산 (과세표준)', r.prior_base, '제104조 제5항');
    if (r.surcharge > 0) out.push({ label: '더 붙는 세율', value: `${rate(r.surcharge)}p`, law: '제104조' });
    total('낼 양도세 (지방소득세 포함)', r.tax);
  }
  return out;
}
