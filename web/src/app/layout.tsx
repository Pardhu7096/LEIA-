import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "LEIA", template: "%s | LEIA" },
  description: "Explore available properties with LEIA.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="flex min-h-dvh flex-col">
        <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:z-10 focus:m-3 focus:rounded-md focus:bg-surface focus:p-3">
          Skip to content
        </a>
        <header className="border-b border-line">
          <div className="page-width flex min-h-20 items-center justify-between gap-4">
            <Link href="/" className="inline-flex items-center gap-3 font-semibold tracking-[0.18em]">
              {/* Reserved for the official LEIA logo artwork. */}
              <span aria-hidden="true" className="size-8 shrink-0 rounded-lg bg-mint" />
              LEIA
            </Link>
            <nav aria-label="Main navigation">
              <Link href="/properties" className="inline-flex min-h-11 items-center rounded-full px-4 text-sm font-semibold hover:bg-mint">
                Properties
              </Link>
            </nav>
          </div>
        </header>
        <main id="main" className="flex-1">
          {children}
        </main>
      </body>
    </html>
  );
}
