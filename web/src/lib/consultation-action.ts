"use server";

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
    const { response } = await requestPublicProperties(`/properties/${propertyId}/enquiries`, undefined, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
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
      return { status: "retry", message: "Too many requests. Wait a few minutes and try again." };
    }
  } catch {
    // Return a generic error and keep the request ID stable for a retry.
  }
  return { status: "retry", message: "We couldn’t confirm receipt. Try sending the request again." };
}
