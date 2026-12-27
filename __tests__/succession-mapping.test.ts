import { describe, expect, it } from 'vitest';
import { fromSupabase } from '@/lib/succession/from-supabase';

const m = (id: string, relation: string, age: number) => ({ id, name: id, relation, age, cash_hold: 1, annual_income: 0.5 });
const asset = (p: object) => ({ id: 'a', name: '자산', asset_type: '토지', owner_member_id: 'S', current_value: 10, acquisition_cost: 4, acquisition_date: '2010-03-01', ...p });

describe('기존 KYN 데이터 변환', () => {
  it('세대 관계를 그래프로 연결한다', () => {
    const { family } = fromSupabase([m('S', '본인', 50), m('W', '배우자', 48), m('C', '자녀', 20), m('P', '부모', 80)], [asset({})], 2027);
    const by = Object.fromEntries(family.members.map((x) => [x.id, x]));
    expect(by.C.parent_ids).toEqual(['S', 'W']);
    expect(by.S.parent_ids).toEqual(['P']);
    expect(by.S.spouse_id).toBe('W');
    expect(family.assets[0].market_value).toBe(10 * 1e8);
    expect(family.synthetic).toBe(false);
  });
  it('빠진 자산과 채운 가정을 숨기지 않는다', () => {
    const { family, notes } = fromSupabase([m('S', '본인', 50), m('U', '삼촌', 60)], [asset({ owner_member_id: null }), asset({ id: 'b', acquisition_cost: 0 })], 2027);
    expect(family.assets).toHaveLength(1);
    expect(notes.join()).toContain('소유자나 가격이 없음');
    expect(notes.join()).toContain('취득가가 없어');
    expect(notes.join()).toContain('U');
  });
});
