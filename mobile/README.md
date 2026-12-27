# KYN 앱 (Expo)

웹과 같은 `/api/succession`과 `lib`을 쓴다. 계산은 서버가 한다.

```bash
npm install            # 저장소 맨 위
cd mobile && npm install
cp .env.example .env   # 화면 서버 주소와 Supabase 공개 키
npx expo start         # Expo Go로 QR 코드를 찍는다
```

휴대폰과 컴퓨터가 같은 와이파이에 있어야 하고, 화면 서버(`npm run phone`)가 켜져 있어야 한다. 스토어용 빌드에는 Apple·Google 개발자 계정과 HTTPS 주소가 필요하다.
