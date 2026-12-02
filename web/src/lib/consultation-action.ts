"use server";

import { signEnquiry } from "./enquiry-relay";
import { previewMode } from "./preview-gate";
import { requestPublicProperties } from "./properties";

export type ConsultationState = {
  status: "idle" | "success" | "validation" | "unavailable" | "retry";
  fields?: string[];
  message?: string;
};

function text(form: FormData, name: string) {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}

export async function submitConsultation(
  propertyId: string,
  _previous: ConsultationState,
  form: FormData,
): Promise<ConsultationState> {
  // A private preview (or a misconfigured one) never relays enquiries.
  if (previewMode() !== "off") {
    return { status: "unavailable", message: "Consultation requests are turned off in this preview." };
  }
  if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(propertyId)) {
    return { status: "unavailable", message: "This property is no longer available." };
  }

  const body = {
    request_id: text(form, "request_id"),
    customer_name: text(form, "customer_name"),
    phone: text(form, "phone"),
    email: text(form, "email").trim() || null,
    preferred_contact_time: text(form, "preferred_contact_time").trim() || null,
    message: text(form, "message").trim() || null,
    consent: form.get("consent") === "yes",
    website: text(form, "website"),
  };

  try {
    const id = propertyId.toLowerCase();
    const payload = JSON.stringify(body);
    const relay = await signEnquiry(id, payload);
    const { response } = await requestPublicProperties(`/properties/${id}/enquiries`, undefined, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-LEIA-Enquiry-Relay": relay },
      body: payload,
    });

    if (response.status === 204) return { status: "success" };
    if (response.status === 404) {
      return { status: "unavailable", message: "This property is no longer accepting consultation requests." };
    }
    if (response.status === 422) {
      const data = await response.json();
      const fields = data?.detail?.fields;
      return {
        status: "validation",
        fields: Array.isArray(fields) ? fields.filter((value: unknown) => typeof value === "string") : [],
        message: "Check the form and try again.",
      };
    }
    if (response.status === 409) {
      return { status: "retry", message: "Refresh the listing before sending a different request." };
    }
    if (response.status === 429) {
      const seconds = Number(response.headers.get("Retry-After"));
      const minutes = Math.max(1, Math.ceil(seconds / 60));
      const wait = seconds > 0 && Number.isFinite(seconds)
        ? `Wait about ${minutes} ${minutes === 1 ? "minute" : "minutes"} before trying again.`
        : "Wait before trying again.";
      return { status: "retry", message: `Too many requests. ${wait}` };
    }
  } catch {
    // Return a generic error and keep the request ID stable for a retry.
  }
  return { status: "retry", message: "We couldn’t confirm receipt. Try sending the request again." };
}
