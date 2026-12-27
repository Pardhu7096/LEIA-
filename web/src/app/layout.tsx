import { AccountNav, AccountProvider } from "@/components/customer-account";
import { AskLink } from "@/components/ask-link";
import Image from "next/image";
import brand from "./leia-header.png";
import badge from "./leia.png";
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
        <AccountProvider>
        <header className="border-b border-line bg-paper">
          <div className="page-width grid grid-cols-[auto_1fr] items-center gap-y-1 py-2 sm:flex sm:min-h-[4.75rem] sm:justify-between sm:gap-4">
            <Link
              href="/"
              aria-label="LEIA home"
              className="shrink-0"
            >
              <Image src={brand} alt="LEIA" unoptimized className="h-12 w-16 rounded-md sm:h-[60px] sm:w-20" />
            </Link>
            <nav aria-label="Main navigation" className="col-span-2 row-start-2 flex items-center justify-between gap-3 border-t border-line pt-1 sm:border-none sm:pt-0 sm:ml-auto sm:gap-7">
              <AskLink />
              <Link href="/properties" className="secondary-action min-h-10 px-4 py-2 sm:px-5">
                Browse <span className="hidden sm:inline">properties</span>{" "}
                <span aria-hidden="true">
                  <Arrow />
                </span>
              </Link>
            </nav>
            <nav aria-label="Customer account" className="col-start-2 row-start-1 flex items-center justify-end gap-4 sm:ml-4">
              <AccountNav />
            </nav>
          </div>
        </header>
        <main id="main" className="flex-1">
          {children}
        </main>
        <footer className="mt-10 border-t border-line">
          <div className="page-width flex flex-wrap items-center justify-between gap-x-8 gap-y-2 py-6 text-sm text-muted">
            <Image src={badge} alt="LEIA AI Real Estate Assistant — Dream, Explore, Own" unoptimized width={144} height={144} className="rounded-full" />
            <span>Properties in Visakhapatnam</span>
            <a href="https://leiahomes.in/privacy-policy" className="underline underline-offset-4">Privacy policy</a>
            <Link href="/account-deletion" className="underline underline-offset-4">
              Delete your LEIA account
            </Link>
          </div>
        </footer>
        </AccountProvider>
      </body>
    </html>
  );
}
