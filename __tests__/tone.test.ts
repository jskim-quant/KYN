import { readFileSync } from 'fs';
import { describe, expect, it } from 'vitest';
import type { Detail, PlanRow } from '@/lib/succession/types';
import { atDeath, GOAL, planName, soft, won } from '@/lib/succession/tone';

describe('화면 말투', () => {
  it('금액을 말하듯 적는다', () => {
    expect([1.58e9, 1e9, 5e7, 8e6, 1.25e7, 9.96e7, -3.8e8, 0].map(won)).toEqual(['15억 8천만원', '10억원', '5천만원', '800만원', '1,300만원', '1억원', '-3억 8천만원', '0원']);
  });
  it('어미만 바꾸고 숫자와 조건은 남긴다', () => {
    expect(soft('비상장주식 양도다. 양도소득세 20~25%와 증권거래세 0.35%를 계산했다')).toBe('비상장주식 양도예요. 양도소득세 20~25%와 증권거래세 0.35%를 계산했어요');
    expect(soft('비적격합병이다. 원금 전체가 증여로 판단될 수 있다')).toBe('비적격합병이에요. 원금 전체가 증여로 판단될 수 있어요');
    expect(soft('바꿀 말이 없는 이름')).toBe('바꿀 말이 없는 이름');
  });
  it('서버가 보내는 안내 문구에 문어체 어미가 남지 않는다', () => {
    const src = ['substance', 'service', 'stopping', 'multistop', 'calibrate', 'regions', 'stress', 'frontier'].map((f) => readFileSync(`backend/app/succession/${f}.py`, 'utf8').replace(/"""[\s\S]*?"""/g, '').replace(/#.*$/gm, '')).join('\n');
    const lines = Array.from(src.matchAll(/"([^"\n]*[가-힣]다(?:\.[^"\n]*)?)"/g)).map((m) => m[1]);
    expect(lines.length).toBeGreaterThan(60);
    expect(lines.map(soft).filter((x) => /[가-힣]다(?=[.:]|$)/.test(x))).toEqual([]);
  });
  it('거래가 없는 방법은 상속 때 할 일로 이름을 짓는다', () => {
    const config = { spouse_share: 'none', installment: true, bridge_loan: true };
    const p = { id: 'a', name: '보유', steps: [], config } as unknown as PlanRow;
    expect(planName(p, {}, {}, 'hold')).toBe('상속 때 자녀에게 바로 넘기기, 상속세는 담보대출로 내기');
    expect(atDeath({ spouse_share: 'legal', installment: true, bridge_loan: false })).toEqual([]);
  });
  it('목적 이름이 서버와 맞는다', () => {
    const src = readFileSync('backend/app/succession/optimize.py', 'utf8') + readFileSync('backend/app/succession/service.py', 'utf8');
    Object.keys(GOAL).forEach((k) => expect(src).toContain(k));
  });
  it('전략 이름을 거래에서 만든다', () => {
    const p = { id: 'a', name: '긴 이름', steps: [] } as unknown as PlanRow;
    const t = (x: object) => ({ probability: 1, rules: [], year: 2027, to: null, ...x });
    const d = { a: { transactions: [t({ kind: 'sell', from: 'G', asset: 'L', fraction: 0.35 }), t({ kind: 'gift_cash', from: 'G', to: 'C' }), t({ kind: 'gift_cash', from: 'G', to: 'D' }), t({ kind: 'invest', from: 'G' })] } } as unknown as Record<string, Detail>;
    const n = { G: '조부', C: '손자1', D: '손자2', L: '토지' };
    expect(planName(p, d, n, 'hold')).toBe('토지 35% 팔기, 손자1·손자2에게 현금 증여');
    expect(planName(p, {}, n, 'hold')).toBe('긴 이름'); expect(planName({ ...p, id: 'hold' }, d, n, 'hold')).toBe('그대로 두기');
  });
});
