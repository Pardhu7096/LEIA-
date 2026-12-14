import "server-only";

export function publicConsultationsEnabled() {
  return process.env.LEIA_PUBLIC_CONSULTATIONS_ENABLED === "true" &&
    Buffer.byteLength(process.env.LEIA_ENQUIRY_RELAY_SECRET ?? "") >= 32;
}

// Optional owner-approved public phone (E.164). Invalid or unset values hide the call link.
export function publicContactPhone() {
  const phone = (process.env.LEIA_PUBLIC_CONTACT_PHONE ?? "").trim();
  return /^\+[1-9][0-9]{7,14}$/.test(phone) ? phone : null;
}
