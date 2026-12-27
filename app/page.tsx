import Link from 'next/link';
import { Noto_Serif_KR, Noto_Sans_KR } from 'next/font/google';

const serif = Noto_Serif_KR({ subsets: ['latin'], weight: ['300','400','500','600'] });
const sans  = Noto_Sans_KR ({ subsets: ['latin'], weight: ['300','400','500','700'] });

export default function HomePage() {
  return (
    <div className={`lp ${sans.className}`}>

      {/* Nav */}
      <nav className="lp-nav">
        <Link href="/" style={{ textDecoration: 'none' }}>
          <span className="kyn-wordmark">KYN</span>
        </Link>
        <div className="lp-nav-right">
          <Link href="/auth/login" className="lp-navlink">로그인</Link>
          <Link href="/auth/signup" className="lp-btn-sm">시작하기</Link>
        </div>
      </nav>

      {/* Split */}
      <div className="lp-split">

        {/* LEFT — Hero */}
        <section className="lp-left">
          <div className="hero">
            <span className="hero-eyebrow">가족 자산 이전 설계 엔진</span>
            <h1 className={`lp-h1 ${serif.className}`}>
              부의 이전
              <span className="hero-line2">설계하는 가족</span>
            </h1>
            <p className="hero-sub">
              자산은 충분하지만, 현금은 부족합니다.<br />
              설계가 없으면 무너지는 건 세금이 아니라 <strong>자산</strong>입니다.
            </p>
            <div className="cta-row">
              <Link href="/auth/signup" className="cta-primary">가족 계정 만들기</Link>
              <Link href="/demo" className="cta-link">예시 가족으로 둘러보기</Link>
            </div>
          </div>
        </section>

        {/* RIGHT — Questions + Tools */}
        <aside className="lp-right">
          <div>
            <div className="col-label">핵심 질문</div>
            <div className="qlist">
              {[
                { n: '01', q: '현금흐름이 버틸 수 있는가', p: '가진 현금과 금융자산으로 상속세를 낼 수 있는지, 얼마가 모자라는지 계산합니다.' },
                { n: '02', q: '어떤 자산을, 언제, 누구에게', p: '증여, 매매, 대여, 가족법인을 조합하고 세금을 낸 뒤의 가족 순자산으로 비교합니다.' },
                { n: '03', q: '가정이 틀려도 유리한가', p: '부동산 가격, 투자수익률, 사망 시점이 달라질 때도 그대로 두는 것보다 나은지 확인합니다.' },
              ].map(item => (
                <div key={item.n} className="qitem">
                  <span className={`qn ${serif.className}`}>{item.n}</span>
                  <div>
                    <h4>{item.q}</h4>
                    <p>{item.p}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div>
            <div className="col-label">진행 순서</div>
            <div className="tools">
              {[
                { t: '가족·자산', d: '누가 무엇을 가졌는지 적으면 지금 상속될 때의 세금이 나옵니다' },
                { t: '전략', d: '넘길 수 있는 조합을 계산해 그대로 두는 경우와 비교합니다' },
                { t: '실행', d: '고른 전략을 해마다 할 일, 준비 서류, 신고 기한으로 바꿉니다' },
              ].map(tool => (
                <div key={tool.t} className="tool">
                  <div className="tool-t">{tool.t}</div>
                  <div className="tool-d">{tool.d}</div>
                </div>
              ))}
            </div>
          </div>
        </aside>
      </div>

    </div>
  );
}
