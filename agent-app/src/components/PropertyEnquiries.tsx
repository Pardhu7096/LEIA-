import { useEffect, useState } from "react";
import { ActivityIndicator, Linking, Pressable, Text, View } from "react-native";
import { errorMessage, readResponse } from "../lib/propertyApi";
import type { StaffFetch } from "../lib/staffSession";
import { styles as s } from "../styles/property.styles";

type Enquiry = {
  id: string;
  customer_name: string;
  phone: string;
  email: string | null;
  preferred_contact_time: string | null;
  message: string | null;
  created_at: string;
};

type EnquiryPage = { enquiries: Enquiry[]; next_offset: number | null };

function isPage(value: unknown): value is EnquiryPage {
  if (!value || typeof value !== "object") return false;
  const page = value as EnquiryPage;
  return Array.isArray(page.enquiries) && page.enquiries.every((item) =>
    item && typeof item.id === "string" && typeof item.customer_name === "string" &&
    typeof item.phone === "string" && /^\+[1-9][0-9]{7,14}$/.test(item.phone) &&
    typeof item.created_at === "string" &&
    [item.email, item.preferred_contact_time, item.message].every((field) => field === null || typeof field === "string")
  ) && (page.next_offset === null || Number.isSafeInteger(page.next_offset));
}

export default function PropertyEnquiries({ propertyId, authFetch, onClose }: {
  propertyId: string;
  authFetch: StaffFetch;
  onClose: () => void;
}) {
  const [page, setPage] = useState<EnquiryPage | null>(null);
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [callError, setCallError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function load() {
      setLoading(true);
      setPage(null);
      setError("");
      try {
        const data: unknown = await readResponse(await authFetch(
          `/staff/properties/${encodeURIComponent(propertyId)}/enquiries?offset=${offset}`,
          { signal: controller.signal },
        ));
        if (!isPage(data)) throw new Error("The server returned an invalid enquiry list.");
        if (active) setPage(data);
      } catch (cause) {
        if (active) setError(errorMessage(cause));
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [authFetch, offset, propertyId, refresh]);

  async function call(phone: string) {
    setCallError("");
    try {
      await Linking.openURL(`tel:${phone}`);
    } catch {
      setCallError("Could not open the phone app. Use the displayed number to call.");
    }
  }

  return (
    <View style={s.formSection}>
      <View style={s.actions}>
        <Pressable accessibilityRole="button" style={s.secondary} onPress={onClose}>
          <Text style={s.secondaryText}>Close enquiries</Text>
        </Pressable>
        <Pressable accessibilityRole="button" style={s.secondary} disabled={loading} onPress={() => {
          setOffset(0);
          setRefresh((value) => value + 1);
        }}>
          <Text style={s.secondaryText}>{error ? "Retry enquiries" : "Refresh enquiries"}</Text>
        </Pressable>
      </View>
      {loading ? <ActivityIndicator accessibilityLabel="Loading enquiries" color="#355E4B" /> : null}
      {error ? <Text style={s.error} accessibilityRole="alert">{error}</Text> : null}
      {callError ? <Text style={s.error} accessibilityRole="alert">{callError}</Text> : null}
      {page && !page.enquiries.length ? <Text style={s.muted}>No consultation requests on this page.</Text> : null}
      {page?.enquiries.map((enquiry) => (
        <View key={enquiry.id} style={s.panel}>
          <Text style={s.propertyTitle}>{enquiry.customer_name}</Text>
          <Text style={s.muted}>Received {new Date(enquiry.created_at).toLocaleString()}</Text>
          <Text style={s.muted} selectable>{enquiry.phone}</Text>
          {enquiry.email ? <Text style={s.muted} selectable>{enquiry.email}</Text> : null}
          {enquiry.preferred_contact_time ? <Text style={s.muted}>Preferred time: {enquiry.preferred_contact_time}</Text> : null}
          {enquiry.message ? <Text style={s.muted}>{enquiry.message}</Text> : null}
          <Pressable accessibilityRole="button" style={s.secondary} onPress={() => void call(enquiry.phone)}>
            <Text style={s.secondaryText}>Call customer</Text>
          </Pressable>
        </View>
      ))}
      <View style={s.actions}>
        {page && offset > 0 ? (
          <Pressable accessibilityRole="button" style={s.secondary} onPress={() => setOffset(Math.max(0, offset - 50))}>
            <Text style={s.secondaryText}>Newer enquiries</Text>
          </Pressable>
        ) : null}
        {page && page.next_offset !== null ? (
          <Pressable accessibilityRole="button" style={s.secondary} onPress={() => setOffset(page.next_offset!)}>
            <Text style={s.secondaryText}>Older enquiries</Text>
          </Pressable>
        ) : null}
      </View>
    </View>
  );
}
