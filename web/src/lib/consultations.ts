import "server-only";

export function publicConsultationsEnabled() {
  return process.env.LEIA_PUBLIC_CONSULTATIONS_ENABLED === "true" &&
    Buffer.byteLength(process.env.LEIA_ENQUIRY_RELAY_SECRET ?? "") >= 32;
}
