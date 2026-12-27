"use client";

import { useAccount } from "@/components/customer-account";
import { useRef, useState, type FormEvent } from "react";
import { requestAccountDeletion } from "@/lib/account-deletion-action";

export function DeletionForm() {
  const {user,forget} = useAccount();
  const receipt = useRef<{ email: string; id: string } | null>(null);
  const submitting = useRef(false);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const email = String(fields.get("email") ?? "").trim().toLowerCase();
    submitting.current = true;
    setPending(true);
    setResult(null);
    try {
      if (receipt.current?.email !== email) receipt.current = { email, id: crypto.randomUUID() };
      const response = await requestAccountDeletion(fields, receipt.current.id);
      if (response.ok && user?.email.toLowerCase() === email) forget();
      setResult(response);
    } catch {
      setResult({ ok: false, message: "Could not confirm deletion. Try again on this page." });
    } finally {
      const password = form.elements.namedItem("password");
      if (password instanceof HTMLInputElement) password.value = "";
      submitting.current = false;
      setPending(false);
    }
  }

  if (result?.ok) return <p role="status" className="rounded-xl border border-line p-4">{result.message}</p>;

  const field = "mt-1 block w-full rounded-lg border border-line bg-paper px-3 py-2";
  return (
    <form method="post" onSubmit={submit} aria-busy={pending} className="space-y-5 rounded-xl border border-line bg-surface p-5">
      <fieldset disabled={pending} className="space-y-4">
        <label className="block font-medium">LEIA email address
          <input className={field} name="email" type="email" autoComplete="username" maxLength={254} required />
        </label>
        <label className="block font-medium">Current password
          <input className={field} name="password" type="password" autoComplete="current-password" maxLength={128} required />
        </label>
        <label className="flex items-start gap-2">
          <input className="mt-1" name="confirmed" type="checkbox" value="yes" required />
          <span>I understand that my account and saved conversations will be permanently deleted.</span>
        </label>
        <button type="submit" className="rounded-lg bg-red-800 px-4 py-2 font-medium text-white disabled:opacity-60">
          {pending ? "Deleting account…" : "Permanently delete account"}
        </button>
      </fieldset>
      {result && <p role="alert" className="text-sm text-red-800">{result.message}</p>}
    </form>
  );
}
