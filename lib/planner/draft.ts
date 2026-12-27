import type { Family } from '@/lib/succession/types';

export interface Draft { family: Family; changes: string[] }
const NOT = '(?:지\\s*(?:말|않|마|못)|면\\s*안|기\\s*싫)';

/** 말로 적은 조건을 입력값으로 옮긴다. 알아들은 것만 바꾸고 무엇을 바꿨는지 돌려준다. 이 브라우저 안에서만 읽는다. */
export function draft(text: string, f: Family): Draft | null {
  const changes: string[] = [];
  let assets = f.assets, horizon = f.assumptions.horizon;
  const parts = text.split(/[,.\n]|그리고|(?<=고)\s/).map((x) => x.trim()).filter(Boolean);
  for (const part of parts) {
    // 긴 이름부터 맞춰 '상가'가 '상가2'를 가로채지 않게 한다
    const named = [...f.assets].sort((a, b) => b.name.length - a.name.length).filter((a, _i, all) => part.includes(a.name) && !all.some((b) => b !== a && b.name.includes(a.name) && part.includes(b.name)));
    const every = /모든 (?:자산|재산|부동산)|부동산은|부동산을|전부/.test(part);
    const mine = named.length ? named : every ? f.assets.filter((a) => a.kind !== 'business' && (a.kind !== 'financial' || !/부동산/.test(part))) : [];
    const set = (ids: string[], x: Partial<Family['assets'][number]>, say: string) => { assets = assets.map((a) => (ids.includes(a.id) ? { ...a, ...x } : a)); changes.push(say); };
    const names = mine.map((a) => a.name).join(', '), ids = mine.map((a) => a.id);
    if (mine.length) {
      if (new RegExp(`팔${NOT}`).test(part)) set(ids, { no_sale: true }, `${names}: 팔지 않아요`);
      else if (/팔아도|팔 수 있|매각 가능/.test(part)) set(ids, { no_sale: false }, `${names}: 팔아도 돼요`);
      if (new RegExp(`(?:증여하|주|넘기|옮기)${NOT}`).test(part)) set(ids, { no_transfer: true }, `${names}: 생전에 넘기지 않아요`);
      const to = f.members.filter((m) => part.includes(m.name));
      if (to.length && /에게|한테|만/.test(part) && !new RegExp(`(?:주|넘기|증여하)${NOT}`).test(part)) set(ids, { recipients: to.map((m) => m.id), no_transfer: false }, `${names}: ${to.map((m) => m.name).join(', ')}만 받을 수 있어요`);
    }
    const y = part.match(/(\d{1,2})\s*년\s*(?:뒤|후|동안|까지|간)/);
    if (y && +y[1] >= 1 && +y[1] <= 40 && +y[1] !== horizon) { horizon = +y[1]; changes.push(`${horizon}년 뒤까지 봐요`); }
  }
  return changes.length ? { family: { ...f, assets, assumptions: { ...f.assumptions, horizon } }, changes } : null;
}
