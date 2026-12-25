"use client";

import { useActionState, useState } from "react";
import { submitConsultation, type ConsultationState } from "@/lib/consultation-action";

const fieldMessages = {
  customer_name: "Enter a name between 2 and 100 characters.",
  phone: "Enter a 10-digit Indian mobile number or include the international country code.",
  email: "Enter a valid email address or leave it blank.",
  preferred_contact_time: "Use 100 characters or fewer.",
  message: "Use 500 characters or fewer.",
  consent: "Agree to be contacted to send your request.",
};
type TextField = Exclude<keyof typeof fieldMessages, "consent">;
const initialValues: Record<TextField, string> = {
  customer_name: "", phone: "", email: "", preferred_contact_time: "", message: "",
};
const initial: ConsultationState = { status: "idle" };

export function ConsultationForm({ propertyId, propertyTitle, requestId }: {
  propertyId: string;
  propertyTitle: string;
  requestId: string;
}) {
  const [state, action, pending] = useActionState(submitConsultation.bind(null, propertyId), initial);
  const [values, setValues] = useState(initialValues);
  const [consent, setConsent] = useState(false);

  function error(name: keyof typeof fieldMessages) {
    return state.fields?.includes(name) ? fieldMessages[name] : undefined;
  }

  function field(name: TextField) {
    return {
      id: `consultation-${name}`,
      name,
      value: values[name],
      onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
        setValues({ ...values, [name]: event.target.value }),
      "aria-invalid": error(name) ? true : undefined,
      "aria-describedby": error(name) ? `consultation-${name}-error` : undefined,
    };
  }

  function fieldError(name: keyof typeof fieldMessages) {
    return error(name) && (
      <span id={`consultation-${name}-error`} className="text-xs font-normal text-red-800">{error(name)}</span>
    );
  }

  return (
    <section id="consultation" tabIndex={-1} aria-labelledby="consultation-heading" className="state-panel scroll-mt-5">
      <h2 id="consultation-heading" className="font-display text-3xl tracking-tight">Request a consultation</h2>
      <p className="mt-2 text-sm text-muted">For <span className="font-semibold text-ink">{propertyTitle}</span></p>
      {state.status === "success" ? (
        <p role="status" className="mt-5 rounded-xl bg-mint p-4 text-sm text-brand">
          Request received. The LEIA team will contact you to discuss this property.
        </p>
      ) : (
        <>
          <p className="mt-3 text-sm text-muted">Share your contact details and the team will follow up to arrange a time.</p>
          {state.message && (
            <p role="alert" className="mt-4 rounded-xl bg-red-50 p-4 text-sm text-red-900">{state.message}</p>
          )}
          {/* Keep the submitted values, including consent, when an action returns a retry. */}
          {state.status !== "unavailable" && (
            <form action={action} onReset={(event) => event.preventDefault()} aria-busy={pending} className="mt-5">
              <fieldset disabled={pending} className="grid min-w-0 gap-4 sm:grid-cols-2">
                <input type="hidden" name="request_id" value={requestId} />
                <div aria-hidden="true" className="absolute left-[-10000px] top-auto h-px w-px overflow-hidden">
                  <label>Website<input name="website" tabIndex={-1} autoComplete="off" /></label>
                </div>
                <label className="grid gap-1.5 text-sm font-medium">
                  Name
                  <input {...field("customer_name")} autoComplete="name" required minLength={2} maxLength={100}
                    className="form-control" />
                  {fieldError("customer_name")}
                </label>
                <label className="grid gap-1.5 text-sm font-medium">
                  Phone number
                  <input {...field("phone")} type="tel" autoComplete="tel" required maxLength={30}
                    className="form-control" />
                  {fieldError("phone")}
                </label>
                <label className="grid gap-1.5 text-sm font-medium">
                  Email (optional)
                  <input {...field("email")} type="email" autoComplete="email" maxLength={254} className="form-control" />
                  {fieldError("email")}
                </label>
                <label className="grid gap-1.5 text-sm font-medium">
                  Preferred contact time (optional)
                  <input {...field("preferred_contact_time")} placeholder="e.g. Weekdays after 5 pm IST"
                    maxLength={100} className="form-control" />
                  {fieldError("preferred_contact_time")}
                </label>
                <label className="grid gap-1.5 text-sm font-medium sm:col-span-2">
                  Message (optional)
                  <textarea {...field("message")} rows={3} maxLength={500} className="form-control resize-y py-2.5" />
                  {fieldError("message")}
                </label>
                <div className="sm:col-span-2">
                  <label className="flex min-h-11 cursor-pointer items-start gap-2.5 py-2 text-sm text-muted">
                    <input name="consent" value="yes" type="checkbox" required checked={consent}
                      onChange={(event) => setConsent(event.target.checked)}
                      aria-invalid={error("consent") ? true : undefined}
                      aria-describedby={error("consent") ? "consultation-consent-error" : undefined}
                      className="mt-0.5 size-4 shrink-0 accent-brand" />
                    I agree that LEIA may contact me about this property enquiry.
                  </label>
                  {fieldError("consent")}
                </div>
                <div className="sm:col-span-2">
                  <button type="submit" className="primary-action disabled:opacity-60">
                    {pending ? "Sending request…" : state.status === "retry" ? "Try again" : "Send request"}
                  </button>
                </div>
              </fieldset>
            </form>
          )}
        </>
      )}
    </section>
  );
}
