import { useState } from 'react';
import { Linking } from 'react-native';
import { db, HOME } from '~/session';
import { useKyn } from '~/state';
import { Btn, C, Card, H, Input, Row, Screen, T } from '~/ui';

export default function More() {
  const k = useKyn(), [email, setEmail] = useState(''), [pw, setPw] = useState(''), [busy, setBusy] = useState(false);
  return (
    <Screen title="더보기">
      {k.who === 'user' ? <Card><H>내 계정</H><Row a="로그인" b={k.email} /><Row a="가족" b={k.name || '없음'} /><Btn quiet label="다시 불러오기" onPress={k.reload} /><Btn quiet label="로그아웃" onPress={k.logout} /></Card>
        : <Card><H>로그인</H><T s={14} c={C.soft}>{db ? '로그인하면 웹에 저장한 가족과 계획이 그대로 보여요.' : '이 앱에는 로그인 서버 주소가 아직 없어요. mobile/.env를 채우고 다시 만들어 주세요.'}</T>
          {db && <><Input label="이메일" value={email} onChange={setEmail} autoCapitalize="none" keyboardType="email-address" autoComplete="email" /><Input label="비밀번호" value={pw} onChange={setPw} secureTextEntry autoComplete="current-password" />
            <Btn label={busy ? '확인 중' : '로그인'} off={busy || !email || !pw} onPress={async () => { setBusy(true); await k.login(email, pw); setPw(''); setBusy(false); }} /></>}</Card>}
      <Card><H>연결</H><Row a="화면 서버" b={HOME} /><Btn quiet label="웹에서 열기" onPress={() => void Linking.openURL(`${HOME}/${k.who === 'user' ? 'dashboard' : 'demo'}`)} /></Card>
      <Card><H>개인정보</H><T s={14} c={C.soft} style={{ marginTop: 6 }}>로그인 열쇠는 기기의 보안 저장소에만 있어요. 재산 정보는 휴대폰에 저장하지 않고, 앱을 벗어나면 화면을 가려요. 잠금 화면 알림은 보내지 않아요.</T></Card>
      <Card><T s={13} c={C.soft}>입력한 가정으로 계산한 추정치이고 세무 자문이 아니에요. 실행 전 세무사에게 확인해 주세요.</T></Card>
    </Screen>);
}
