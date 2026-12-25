import type { Metadata } from "next";
import { Arrow } from "@/components/arrow";
import Link from "next/link";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "LEIA | Find property in Visakhapatnam", template: "%s | LEIA" },
  description: "Explore available houses, flats and plots in Visakhapatnam with LEIA.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en-IN">
      <body className="flex min-h-dvh flex-col">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:z-10 focus:m-3 focus:rounded-md focus:bg-surface focus:p-3"
        >
          Skip to content
        </a>
        <header className="border-b border-line bg-paper">
          <div className="page-width flex min-h-[4.75rem] items-center justify-between gap-4">
            <Link
              href="/"
              aria-label="LEIA home"
              className="flex items-center gap-2 text-[1.35rem] font-semibold tracking-[0.22em] text-brand"
            >
              <svg width="35" height="38" viewBox="0 0 36 38" aria-hidden="true">
                <path fill="currentColor" d="M1 35V17Q1 1 18 1t17 16v18h-6V17Q29 6 18 6T7 17v13h17v5Z" />
                <path fill="#be7537" d="M18 10q1 7 8 8-7 1-8 8-1-7-8-8 7-1 8-8" />
              </svg>
              LEIA
            </Link>
            <nav aria-label="Main navigation" className="flex items-center gap-3 sm:gap-7">
              <Link href="/#ask" className="font-semibold text-brand text-sm">
                Ask LEIA
              </Link>
              <Link href="/properties" className="secondary-action min-h-10 px-4 py-2 sm:px-5">
                Browse <span className="hidden sm:inline">properties</span>{" "}
                <span aria-hidden="true">
                  <Arrow />
                </span>
              </Link>
            </nav>
          </div>
        </header>
        <main id="main" className="flex-1">
          {children}
        </main>
        <footer className="mt-10 border-t border-line">
          <div className="page-width flex flex-wrap items-center justify-between gap-x-8 gap-y-2 py-6 text-sm text-muted">
            <span className="font-semibold tracking-[0.24em] text-brand">LEIA</span>
            <span>Properties in Visakhapatnam</span>
            <Link href="/account-deletion" className="underline underline-offset-4">
              Delete your LEIA account
            </Link>
          </div>
        </footer>
      </body>
    </html>
  );
}
