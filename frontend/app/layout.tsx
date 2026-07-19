import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import "./globals.css";


export const metadata: Metadata = {
  title: "UGC 가이드 검수",
  description: "브랜드 가이드라인을 체크리스트로 바꾸고 UGC 영상 적합도를 평가하는 로컬 MVP",
};


export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="ko">
      <body>
        <header className="site-header">
          <div className="header-inner">
            <Link className="home-icon" href="/" aria-label="초기 화면으로 이동" title="홈">
              <span aria-hidden="true">⌂</span>
            </Link>
            <nav aria-label="주요 메뉴">
              <Link href="/">캠페인</Link>
              <Link href="/campaigns/new" className="nav-cta">새 캠페인</Link>
            </nav>
          </div>
        </header>
        <main className="page-shell">{children}</main>
        <footer className="site-footer">외부 AI 없이 로컬에서 실행되는 UGC 가이드 검수 도구</footer>
      </body>
    </html>
  );
}
