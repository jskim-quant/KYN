export const EOK = 1e8;
export const eok = (v: number | null | undefined, digits = 1) =>
  v == null || !Number.isFinite(v) ? '-' : `${(v / EOK).toLocaleString('ko-KR', { minimumFractionDigits: digits, maximumFractionDigits: digits })}억`;
export const signed = (v: number, digits = 1) => { const z = Math.abs(v / EOK) < 0.5 * 10 ** -digits; return `${v > 0 && !z ? '+' : ''}${eok(z ? 0 : v, digits)}`; };
export const pct = (v: number | null | undefined, digits = 0) => (v == null ? '-' : `${(v * 100).toFixed(digits)}%`);

export const KIND_LABEL: Record<string, string> = {
  payment_in_kind: '물납',
  gift_asset: '증여', burdened_gift: '부담부증여', gift_cash: '현금 증여', corp_gift: '법인에 현금 증여', heir_sell: '물려받은 뒤 매각', sell: '외부 매각', related_sale: '가족 간 매매',
  exchange: '교환', family_loan: '가족 대여', contribution: '법인 출자', capital_increase: '증자', contribute: '현물출자', capital_reduction: '주식 소각(감자)', merge: '합병', invest: '금융투자', borrow: '담보대출', repay: '대출 상환',
};
export const TAX_LABEL: Record<string, string> = {
  inheritance: '상속세', settle_inheritance: '남은 상속세(기간 말 정산)', gift: '증여세', cgt: '양도소득세', acquisition: '취득세',
  settle_acquisition: '남은 상속 취득세', income: '임대·금융소득세', holding: '보유세', corporate: '법인세', settle_corporate: '법인 청산·배당세',
  registration: '등록면허세', securities: '증권거래세',
};
export const RULE_STATUS: Record<string, string> = {
  official_verified: '전문가 검토', text_checked: '원문 대조', secondary_checked: '2차 자료 확인', pending_review: '미확인',
};
