import { soft } from '@/lib/succession/tone';
import type { RuleRow } from '@/lib/succession/types';
import { tasks } from './tasks';
import type { Selection } from './types';

export interface Check { key: string; group: '거래' | '돈' | '법령' | '가정'; label: string; why: string; law?: string }

/** 거래 종류마다 세무사가 봐야 하는 것. 세율이나 금액은 적지 않고 무엇을 확인할지만 적는다. */
const DEAL: Record<string, [string, string, string?][]> = {
  value: [['시가와 평가 방법', '감정가액, 최근 거래가 가운데 세무서가 받아들일 금액으로 계산했는지 봐요.', '상속세 및 증여세법 제60조~제66조']],
  gift: [['10년 안의 다른 증여', '빠진 과거 증여가 있으면 합산되어 세금이 늘어요.', '상속세 및 증여세법 제47조']],
  burdened_gift: [['넘기는 빚이 진짜 빚인지', '받는 사람이 자기 소득으로 갚을 수 있어야 빚으로 인정받아요.', '상속세 및 증여세법 제47조 제3항']],
  related_sale: [['가족끼리의 매매 가격과 대금', '시가와 차이가 크거나 돈이 실제로 오가지 않으면 증여로 볼 수 있어요.', '상속세 및 증여세법 제35조, 제44조']],
  family_loan: [['빌려주는 조건', '차용증, 이자, 실제 상환 기록이 있어야 증여가 아니라고 설명할 수 있어요.', '상속세 및 증여세법 제41조의4']],
  corporation: [['법인을 쓰는 이유와 주주 이익', '세금 말고도 사업 목적이 있는지, 주주에게 넘어간 이익이 증여로 과세되는지 봐요.', '상속세 및 증여세법 제45조의5']],
  shares: [['비상장주식 평가', '순자산과 순손익으로 계산한 주식 가치가 맞는지 봐요.', '상속세 및 증여세법 제63조']],
  merge: [['합병 요건', '적격합병 요건과 사후관리, 합병비율을 확인해요.', '법인세법 제44조']],
  corp_gift: [['법인에 주는 돈과 주주 이익', '주주마다 1년 이익이 1억원 아래인지, 해마다 나눠 주는 것이 하나의 증여로 보이지 않는지 봐요.', '상속세 및 증여세법 제45조의5, 제43조']],
  heir_sell: [['상속재산 평가와 파는 때', '상속 뒤 6개월 안에 팔면 판 값이 평가액이 돼요. 더 늦게 팔면 평가액과 판 값의 차이에 양도세가 붙어요.', '소득세법 시행령 제163조 제9항']],
  sell: [['취득가액과 필요경비', '취득 때 계약서가 없으면 양도세가 달라져요.', '소득세법 제97조']],
};
const GROUPS: Record<string, string[]> = {
  gift_asset: ['value', 'gift'], burdened_gift: ['value', 'gift', 'burdened_gift'], gift_cash: ['gift'], corp_gift: ['corp_gift', 'corporation'], heir_sell: ['value', 'heir_sell'], related_sale: ['value', 'related_sale', 'sell'], exchange: ['value'], sell: ['sell'],
  family_loan: ['family_loan'], contribution: ['corporation'], capital_increase: ['corporation', 'shares'], contribute: ['corporation', 'shares', 'value'], capital_reduction: ['shares'], merge: ['merge', 'shares'],
};

/** 고른 계획에서 점검표를 만든다. 계산기가 스스로 확신하지 못한 것과 거래마다 확인할 것이 들어간다. */
export function checklist(s: Selection, rules: RuleRow[] = []): Check[] {
  const out: Check[] = [];
  const add = (c: Check) => { if (!out.some((x) => x.key === c.key)) out.push(c); };
  const all = tasks(s);
  s.plan.findings.filter((f) => f.level === 'expert_review').forEach((f) => add({ key: `finding:${f.code}`, group: '거래', label: soft(f.message), why: '계산기가 판단하지 못해 사람이 정해야 해요.', law: f.law || undefined }));
  all.forEach((t) => (GROUPS[t.tx.kind] ?? []).forEach((g) => DEAL[g].forEach(([label, why, law]) => add({ key: `deal:${g}`, group: '거래', label, why, law }))));
  if (all.some((t) => t.tx.from && !t.conditional && (t.dues.length || (t.tx.bank_loan ?? 0) > 0))) add({ key: 'money:source', group: '돈', label: '세금과 대금의 자금출처', why: '받는 사람이 낼 세금을 다른 가족이 대신 내면 그것도 증여가 돼요.', law: '상속세 및 증여세법 제45조' });
  if (all.some((t) => (t.tx.bank_loan ?? 0) > 1e6 || t.tx.kind === 'borrow')) add({ key: 'money:loan', group: '돈', label: '은행 대출 가능 금액', why: '대출 심사는 가정으로 계산했어요. 은행 확인이 필요해요.' });
  if (all.length) add({ key: 'money:deadline', group: '돈', label: '신고와 납부 기한', why: '거래한 날에 맞춰 신고 기한과 납부 방법을 확인해요.' });
  const used = new Set(all.flatMap((t) => t.tx.rules));
  rules.filter((r) => used.has(r.rule_id) && r.status !== 'official_verified' && r.status !== 'text_checked').forEach((r) => add({ key: `rule:${r.rule_id}`, group: '법령', label: `${r.law} ${r.article}`, why: '2차 자료로만 확인한 규칙이에요. 법령 원문과 맞는지 봐 주세요.', law: `${r.law} ${r.article}` }));
  add({ key: 'law:date', group: '법령', label: '거래하는 날의 세법', why: '계산한 뒤 바뀐 법이 있는지, 시행일이 거래일과 맞는지 확인해요.' });
  add({ key: 'law:abuse', group: '법령', label: '거래의 실질', why: '여러 거래를 묶어 하나의 거래로 볼 여지가 있는지 판단해요.', law: '국세기본법 제14조' });
  add({ key: 'assume:family', group: '가정', label: '가족과 거주지', why: '가족관계, 한국 거주자인지, 해외 재산이 있는지 확인해요.' });
  if (s.plan.config?.spouse_share && s.plan.config.spouse_share !== 'legal') add({ key: 'assume:split', group: '가정', label: '상속 때 나누는 방법', why: '법정상속분과 다르게 나누는 것으로 계산했어요. 유류분과 가족 합의를 확인해요.', law: '민법 제1112조' });
  return out;
}
