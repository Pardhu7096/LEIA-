"use client";

import Link from "next/link";

export function AskLink() {
  return (
    <Link
      href="/#ask"
      className="font-semibold text-brand text-sm"
      onNavigate={(event) => {
        const panel = document.getElementById("ask");
        if (!panel) return;
        event.preventDefault();
        panel.scrollIntoView({ block: "start" });
        panel.querySelector("input")?.focus({ preventScroll: true });
      }}
    >
      Ask LEIA
    </Link>
  );
}
