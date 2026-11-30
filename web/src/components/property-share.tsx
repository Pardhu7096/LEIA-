"use client";

import { useState } from "react";

export function PropertyShare() {
  const [message, setMessage] = useState("");

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(window.location.origin + window.location.pathname);
      setMessage("Link copied");
    } catch {
      setMessage("Copy the page URL from your address bar.");
    }
  }

  return (
    <div>
      <button type="button" onClick={copyLink} className="secondary-action cursor-pointer bg-surface">
        Copy property link
      </button>
      <p role="status" className={message ? "mt-2 text-xs text-muted" : "sr-only"}>{message}</p>
    </div>
  );
}
