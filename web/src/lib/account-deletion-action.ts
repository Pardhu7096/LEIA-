"use server";

import { requestPublicProperties } from "./properties";

export async function requestAccountDeletion(form: FormData, requestId: string) {
  if (!(form instanceof FormData) || typeof requestId !== "string") {
    return { ok: false, message: "Check your account details and confirm deletion." };
  }
  const email = form.get("email");
  const password = form.get("password");
  if (typeof email !== "string" || !email.trim() || email.length > 254 ||
      typeof password !== "string" || !password || password.length > 128 ||
      form.get("confirmed") !== "yes" ||
      !/^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i.test(requestId)) {
    return { ok: false, message: "Enter your LEIA email and password and confirm deletion." };
  }

  try {
    const { response } = await requestPublicProperties("/auth/account-deletion", undefined, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: email.trim(), password, confirmed: true, request_id: requestId }),
    });
    if (response.status === 204) return { ok: true, message: "Your LEIA account has been deleted." };
    if (response.status === 401) return { ok: false, message: "Could not verify your LEIA account. Check your email and password." };
    if (response.status === 429) return { ok: false, message: "Too many attempts. Wait before trying again." };
    if (response.status === 400) return { ok: false, message: "Check your account details and confirm deletion." };
  } catch {
    // Never log or return the request body, including credentials.
  }
  return { ok: false, message: "Could not confirm deletion. Try again on this page." };
}
