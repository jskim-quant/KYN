import type { Projection } from './types';

export const FLOW_LABEL: [string, string][] = [
  ['salary', '벌어들인 소득'], ['rent', '임대·사업 수입'], ['investment', '이자·배당'], ['living', '생활비'], ['interest', '대출 이자'], ['principal', '가족 사이 원금 상환'],
  ['holding_tax', '보유세'], ['income_tax', '소득세·법인세'], ['transfer_tax', '상속·증여·취득세'], ['corporate_cost', '법인 운영비'], ['dividend_paid', '나눠 준 배당'], ['moved', '자산 매매와 상속으로 옮긴 돈'],
];
export interface FlowRow { label: string; opening: number; closing: number; net: number; items: Record<string, number> }

/** 한 사람(또는 가족 전체)의 해마다 현금흐름. 처음 돈 + 항목 합계 = 남은 돈이 항상 맞는다. */
export function yearly(p: Projection, who: string | null): FlowRow[] {
  const at = who ? [p.ids.indexOf(who)] : p.ids.map((_, i) => i);
  const sum = (v: number[]) => at.reduce((a, i) => a + (v[i] ?? 0), 0);
  return p.flows.map((f) => {
    const items = Object.fromEntries(Object.entries(f.items).map(([k, v]) => [k, sum(v)]));
    return { label: `${f.t}년 차`, opening: sum(f.opening), closing: sum(f.closing), net: Object.values(items).reduce((a, b) => a + b, 0), items };
  });
}

/** 첫해를 열두 달로 나눈다. 보유세는 7월과 9월에 절반씩, 소득세는 5월에, 자산을 옮기며 생긴 돈은 12월에 넣는다. */
const WHEN: Record<string, Record<number, number>> = { holding_tax: { 7: 0.5, 9: 0.5 }, income_tax: { 5: 1 }, transfer_tax: { 12: 1 }, moved: { 12: 1 } };
export function monthly(first: FlowRow): FlowRow[] {
  let cash = first.opening;
  return Array.from({ length: 12 }, (_, i) => {
    const items = Object.fromEntries(Object.entries(first.items).map(([k, v]) => [k, WHEN[k] ? v * (WHEN[k][i + 1] ?? 0) : v / 12]));
    const net = Object.values(items).reduce((a, b) => a + b, 0);
    const opening = cash;
    cash += net;
    return { label: `${i + 1}월`, opening, closing: cash, net, items };
  });
}
