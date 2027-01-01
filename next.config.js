const dev = process.env.NODE_ENV !== 'production';
const origin = (u) => { try { return new URL(u).origin; } catch { return ''; } };
const supabase = origin(process.env.NEXT_PUBLIC_SUPABASE_URL);

// 이 앱과 로그인 서버 말고는 어디로도 자료를 보내지 못하게 한다.
// Next.js가 화면을 켤 때 쓰는 인라인 스크립트 때문에 script-src에 'unsafe-inline'이 남아 있다.
const csp = [
  "default-src 'self'", `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ''}`, "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob:", "font-src 'self'",
  `connect-src 'self' ${supabase} ${origin(process.env.NEXT_PUBLIC_KYN_BACKEND_URL)} ${supabase.replace(/^http/, 'ws')} ${dev ? 'ws:' : ''}`.trim(),
  "worker-src 'self'", "object-src 'none'", "base-uri 'self'", "form-action 'self'", "frame-ancestors 'none'",
].join('; ');

/** @type {import('next').NextConfig} */
const nextConfig = {
  poweredByHeader: false,
  images: { unoptimized: true }, // 이미지 변환 기능을 쓰지 않는다. 지금까지 나온 원격 실행 취약점 여러 개가 여기에 있었다
  headers: async () => [{
    source: '/:path*',
    headers: [
      { key: 'Content-Security-Policy', value: csp },
      { key: 'X-Content-Type-Options', value: 'nosniff' },
      { key: 'X-Frame-Options', value: 'DENY' },
      { key: 'Referrer-Policy', value: 'no-referrer' }, // 공유 주소의 열쇠가 다른 사이트로 새지 않게
      { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=(), payment=()' },
      { key: 'Strict-Transport-Security', value: 'max-age=31536000' }, // https로 열었을 때만 브라우저가 따른다
      { key: 'Cross-Origin-Opener-Policy', value: 'same-origin' },
    ],
  }],
};
module.exports = nextConfig;
