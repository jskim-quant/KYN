export default function Offline() {
  return (
    <main style={{ maxWidth: 480, margin: '20vh auto', padding: 24 }}>
      <h1 style={{ fontFamily: 'var(--serif)', fontSize: 24, fontWeight: 500 }}>인터넷에 연결되어 있지 않습니다</h1>
      <p style={{ color: 'var(--ink-soft)', marginTop: 12, lineHeight: 1.7 }}>
        분석은 서버에서 계산합니다. 연결된 뒤 다시 열어 주세요. 이 기기에는 자산 정보를 저장하지 않았습니다.
      </p>
    </main>
  );
}
