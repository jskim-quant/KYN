import type { Metadata } from 'next';
import Link from 'next/link';
import s from '@/components/planner/planner.module.css';

export const metadata: Metadata = { title: 'KYN 개인정보 안내' };
const ROWS: [string, string, string][] = [
  ['이름, 이메일, 비밀번호', '로그인', '계정을 지울 때까지. 비밀번호는 Supabase가 되돌릴 수 없는 형태로 바꿔 저장해요'],
  ['구성원 이름, 출생연도, 성별, 관계, 소득, 거주국', '세금과 승계 계산', '가족 자료를 지울 때까지'],
  ['자산, 대출, 법인, 증여 이력, 고른 방법', '세금과 승계 계산', '가족 자료를 지울 때까지'],
  ['검토 버전, 의견, 승인 기록', '전문가 검토', '가족 자료를 지울 때까지. 고칠 수 없어요'],
  ['누가 언제 무엇을 바꿨는지', '잘못된 접근 확인', '가족 자료를 지울 때까지. 재산 내용은 적지 않아요'],
  ['계산에 넣은 값과 결과', '분석', '계산 서버의 메모리에 최대 1시간. 디스크에 쓰지 않아요'],
];

export default function Page() {
  return (
    <main className={s.ground} style={{ minHeight: '100vh' }}><div className={s.page}>
      <p className="kyn-wordmark" style={{ fontSize: 22 }}><Link href="/">KYN</Link></p>
      <h1>개인정보 안내</h1>
      <p className={s.lead}>KYN이 어떤 정보를 어디에 두고 언제 지우는지 적었어요. 2026년 12월 28일 기준이에요.</p>
      <section className={s.section}><h2>받는 정보</h2>
        <ul className={s.list}>{ROWS.map(([a, b, c]) => <li key={a}><b>{a}</b><br />쓰는 곳: {b}. 보관: {c}.</li>)}</ul>
        <p className={s.note}>주민등록번호와 계좌번호는 받지 않고, 부동산 위치는 시도까지만 받아요. 나이는 생년월일 대신 출생연도만 받아요. 이름 칸에는 ‘첫째’처럼 별칭을 써도 계산은 같아요.</p></section>
      <section className={s.section}><h2>맡기는 곳과 보내지 않는 곳</h2>
        <ul className={s.list}>
          <li>로그인과 저장은 Supabase가 맡아요. 데이터베이스가 있는 나라는 이 KYN을 설치한 사람이 Supabase에서 고른 지역이에요.</li>
          <li>외부 AI, 광고, 방문 분석 서비스에는 아무것도 보내지 않아요.</li>
          <li>법령 원문을 받을 때 법제처에는 법령 이름, 조문 번호, 날짜만 보내요.</li>
        </ul></section>
      <section className={s.section}><h2>이 기기에 남는 것</h2>
        <ul className={s.list}>
          <li>로그인 상태를 기억하는 쿠키와, 마지막으로 쓴 시각, 화면 설정.</li>
          <li>계정 저장소가 준비되지 않았을 때는 계획도 이 브라우저에 저장해요. 이때는 암호로 잠겨 있지 않으니 여럿이 쓰는 기기에서는 쓰지 마세요.</li>
        </ul></section>
      <section className={s.section}><h2>할 수 있는 것</h2>
        <ul className={s.list}>
          <li>보기와 내려받기: 설정의 ‘내 자료’에서 모두 받을 수 있어요.</li>
          <li>고치기: 가족·자산에서 바로 고쳐요.</li>
          <li>지우기: 설정의 ‘지우기’에서 가족 자료와 계정을 지워요. 지운 자료는 되돌릴 수 없어요. Supabase의 자동 백업을 쓰는 경우 그 백업에서는 보관 기간이 지나야 사라져요.</li>
          <li>다른 가족의 정보를 넣을 때는 먼저 알려 주세요. 14세 미만 자녀의 정보는 법정대리인이 넣어야 해요.</li>
        </ul></section>
      <p className={s.note} style={{ marginTop: 24 }}>문의는 이 KYN을 설치하고 초대한 사람에게 해 주세요.</p>
    </div></main>);
}
