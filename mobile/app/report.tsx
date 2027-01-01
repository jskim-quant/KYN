import { useCallback, useEffect, useState } from 'react';
import { Pressable, View } from 'react-native';
import { won } from '@/lib/succession/tone';
import { tasks } from '@/lib/planner/tasks';
import { checkOf, NotReady, STATE, stateOf, type Event, type Version } from '@/lib/planner/workspace';
import { sharePdf } from '~/pdf';
import { useKyn } from '~/state';
import { Btn, C, Card, H, Row, Screen, T, Warn } from '~/ui';

export default function Report() {
  const k = useKyn(), x = k.selection, [v, setV] = useState<{ list: Version[]; events: Event[] } | null>(null), [note, setNote] = useState(''), [open, setOpen] = useState('');
  const load = useCallback(async () => { if (!k.reviews) return; try { const [list, events] = await Promise.all([k.reviews.versions(), k.reviews.events()]); setV({ list, events }); setNote(''); } catch (e) { setNote(e instanceof NotReady ? '검토 기능을 담을 표가 아직 없어요.' : '검토 기록을 불러오지 못했어요.'); } }, [k.reviews]);
  useEffect(() => { void load(); }, [load, x]);
  return (
    <Screen title="리포트">
      {!x ? <Card><H>아직 고른 방법이 없어요</H><T c={C.soft} s={14} style={{ marginTop: 6 }}>전략에서 하나를 고르면 해마다 할 일과 신고 기한이 여기에 나와요.</T></Card>
        : <Card><H>해마다 할 일</H>{k.stale && <Warn>가족·자산이 바뀌었어요. 다시 계산한 뒤에 실행해 주세요.</Warn>}
          {tasks(x).map((t) => { const on = !!x.progress[t.key]?.done; return (
            <Pressable key={t.key} accessibilityRole="checkbox" accessibilityState={{ checked: on }} onPress={() => k.mark(t.key, !on)} style={{ flexDirection: 'row', gap: 12, paddingVertical: 14, borderTopWidth: 1, borderTopColor: C.line }}>
              <View style={{ width: 24, height: 24, borderWidth: 2, borderColor: on ? C.act : C.soft, backgroundColor: on ? C.act : 'transparent', alignItems: 'center' }}>{on && <T s={14} b c="#fff">✓</T>}</View>
              <View style={{ flex: 1 }}><T b style={on ? { textDecorationLine: 'line-through', color: C.soft } : undefined}>{t.title}</T><T s={14} c={C.soft}>{t.conditional ? '조건부' : `${t.year}년`}, {won(t.amount)}</T>{t.dues.map((d) => <T key={d.tax} s={13} c={C.soft}>{d.tax} {won(d.amount)}: {d.date ?? d.rule}</T>)}</View></Pressable>); })}
          {!tasks(x).length && <T style={{ marginTop: 8 }}>지금 할 거래는 없어요.</T>}</Card>}
      {k.done && k.fresh && <Card><H>PDF 보고서</H><T c={C.soft} s={14}>계산이 끝나고 한 시간 동안 받을 수 있어요.</T><Btn quiet label="PDF 받기" onPress={() => { sharePdf(k.done!.job, x?.plan.id).catch(() => setNote('PDF를 받지 못했어요. 다시 시도해 주세요.')); }} /></Card>}
      <Card><H>저장한 버전과 검토</H>{!!note && <T s={14} c={C.soft}>{note}</T>}
        {v && !v.list.length && <T s={14} c={C.soft} style={{ marginTop: 6 }}>저장한 버전이 없어요. 웹의 실행 화면에서 검토용으로 저장할 수 있어요.</T>}
        {v?.list.map((q) => { const e = v.events.filter((y) => y.version_id === q.id), s = q.payload.selection; return (
          <View key={q.id}><Pressable accessibilityRole="button" onPress={() => setOpen(open === q.id ? '' : q.id)}><Row a={`버전 ${q.no}: ${q.title}`} b={STATE[stateOf(e)]} note={`${q.author_name}, ${q.created_at.slice(0, 10)}`} /></Pressable>
            {open === q.id && <View style={{ paddingBottom: 12 }}><Row a="예상 총세금" b={won(s.metrics.tax_pv)} /><Row a="그대로 둘 때와 세금 차이" b={won(s.metrics.tax_vs_hold)} />{q.payload.checklist.map((c) => <Row key={c.key} a={c.label} b={({ check_ok: '확인', check_issue: '문제' } as Record<string, string>)[checkOf(e, c.key)?.kind ?? ''] ?? '아직'} />)}</View>}</View>); })}</Card>
    </Screen>);
}
