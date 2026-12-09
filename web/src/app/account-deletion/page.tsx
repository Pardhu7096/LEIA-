import type { Metadata } from "next";
import { DeletionForm } from "./deletion-form";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "Delete your LEIA account",
  description: "Request deletion of your LEIA Customer account without using the app.",
};

export default function AccountDeletionPage() {
  const contact = process.env.LEIA_PRIVACY_CONTACT?.trim() ?? "";
  const hasContact = /^[\w.+-]+@[\w.-]+\.[a-z]{2,}$/i.test(contact);
  return (
    <section className="page-width mx-auto max-w-2xl space-y-5 py-10">
      <h1 className="text-3xl font-semibold">Delete your LEIA Customer account</h1>
      <p>Confirm your identity with your LEIA email and password. Deletion signs you out on every device and removes your sign-in details and saved conversations.</p>
      <DeletionForm />
      <p className="text-sm text-muted">LEIA keeps a restricted record to prevent deleted accounts from being restored from backups. The server schedules local deletion records for removal after 29 days. Off-site deletion records become eligible for automatic removal after 35 days and may remain for several more days while removal is processed. Encrypted backups are scheduled to expire after 14 days. Historical business records may keep a de-identified reference where required.</p>
      {hasContact && <p className="text-sm text-muted">If you cannot sign in, or need to remove separately submitted property enquiries, <a className="underline" href={`mailto:${contact}`}>contact LEIA privacy support</a>. Never send your password by email.</p>}
    </section>
  );
}
