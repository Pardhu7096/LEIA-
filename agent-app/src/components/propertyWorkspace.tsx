import type { StaffFetch } from "../lib/staffSession";
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, Text, TextInput, View } from "react-native";

import {
  Availability,
  availabilityActions,
  availabilityRequest,
  canReopen,
  REOPEN_REASON_MAX,
  REOPEN_WARNING,
  reopenRequest,
  RETURN_NOTE,
  returnRequest,
} from "../lib/listingLifecycle";

import {
  errorMessage,
  isProperty,
  PropertySummary,
  readResponse,
} from "../lib/propertyApi";
import { styles as s } from "../styles/property.styles";
import PropertyDraftForm from "./PropertyDraftForm";
import PropertyEnquiries from "./PropertyEnquiries";
import PropertyMedia from "./PropertyMedia";

type Props = {
  authFetch: StaffFetch;
  role: "agent" | "admin";
  onBusyChange: (busy: boolean) => void;
};

export default function PropertyWorkspace({
  authFetch,
  role,
  onBusyChange,
}: Props) {
  const [properties, setProperties] = useState<PropertySummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [editor, setEditor] = useState<{ id: string | null } | null>(null);
  const [mediaDraft, setMediaDraft] = useState<PropertySummary | null>(null);
  const [mediaBusy, setMediaBusy] = useState(false);
  const [enquiryProperty, setEnquiryProperty] = useState<string | null>(null);
  const [success, setSuccess] = useState("");
  const [actionError, setActionError] = useState<{ id: string; message: string } | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const actionInFlight = useRef(false);
  const [review, setReview] = useState<
    (PropertySummary & {
      area_sqft: string | number;
      bedrooms: number | null;
      listing_consent: boolean;
      builder_name?: string | null;
      construction_status?: string;
      rera_number?: string | null;
      rera_source?: string;
    }) | null
  >(null);
  // Admin only: what the agent must correct before this submitted listing can be approved.
  const [returnReason, setReturnReason] = useState<string | null>(null);
  // Admin only: confirmation for moving an approved listing back to draft.
  const [reopening, setReopening] = useState<{ id: string; reason: string } | null>(null);
  // Admin only: confirmation for marking a listing sold, withdrawn or available again.
  const [availabilityChange, setAvailabilityChange] = useState<
    { id: string; target: Availability; label: string; warning: string; reason: string } | null
  >(null);

  // Admin only: confirm the recorded RERA number against the registration documents (migration 014).
  async function verifyRera(verified: boolean) {
    if (!review || actionInFlight.current) return;
    actionInFlight.current = true;
    setActionBusy(true);
    onBusyChange(true);
    setActionError(null);
    try {
      const updated = await readResponse(await authFetch(`/staff/properties/${review.id}/rera-verification`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version: review.version, verified }),
      }));
      setReview(updated);
      setSuccess(verified ? "RERA marked as verified from documents." : "RERA verification removed.");
      setRefresh((value) => value + 1);
    } catch (error) {
      setActionError({ id: review.id, message: errorMessage(error) });
    } finally {
      actionInFlight.current = false;
      setActionBusy(false);
      onBusyChange(false);
    }
  }

  async function listingAction(property: PropertySummary, action: "review" | "submit" | "approve") {
    if (actionInFlight.current) return;
    actionInFlight.current = true;
    setActionBusy(true);
    onBusyChange(true);
    setActionError(null);
    setSuccess("");
    try {
      const path = `/staff/properties/${property.id}`;
      if (action === "review") {
        const details = await readResponse(await authFetch(path));
        if (details.status !== "submitted") throw new Error("Refresh the list to see the current status.");
        setReview(details);
        setReturnReason(null);
        return;
      }
      await readResponse(await authFetch(`${path}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version: property.version }),
      }));
      setReview(null);
      setSuccess(action === "submit" ? "Submitted for admin review." : "Published to LEIA search.");
      setRefresh((value) => value + 1);
    } catch (error) {
      setActionError({ id: property.id, message: errorMessage(error) });
    } finally {
      actionInFlight.current = false;
      setActionBusy(false);
      onBusyChange(false);
    }
  }

  async function returnListing(property: PropertySummary) {
    if (returnReason === null || actionInFlight.current) return;
    setActionError(null);
    let request;
    try {
      request = returnRequest(property, returnReason);
    } catch (error) {
      setActionError({ id: property.id, message: errorMessage(error) });
      return;
    }
    actionInFlight.current = true;
    setActionBusy(true);
    onBusyChange(true);
    try {
      await readResponse(await authFetch(request.path, request.init));
      setReview(null);
      setReturnReason(null);
      setSuccess("Returned to the agent as a draft.");
      setRefresh((value) => value + 1);
    } catch (error) {
      setActionError({ id: property.id, message: errorMessage(error) });
    } finally {
      actionInFlight.current = false;
      setActionBusy(false);
      onBusyChange(false);
    }
  }

  async function changeAvailability(property: PropertySummary) {
    if (!availabilityChange || actionInFlight.current) return;
    setActionError(null);
    let request;
    try {
      request = availabilityRequest(property, availabilityChange.target, availabilityChange.reason);
    } catch (error) {
      setActionError({ id: property.id, message: errorMessage(error) });
      return;
    }
    actionInFlight.current = true;
    setActionBusy(true);
    onBusyChange(true);
    try {
      await readResponse(await authFetch(request.path, request.init));
      setSuccess(availabilityChange.target === "available"
        ? "Listing marked available again."
        : `Listing marked ${availabilityChange.target}. Customers no longer see it.`);
      setAvailabilityChange(null);
      setRefresh((value) => value + 1);
    } catch (error) {
      setActionError({ id: property.id, message: errorMessage(error) });
    } finally {
      actionInFlight.current = false;
      setActionBusy(false);
      onBusyChange(false);
    }
  }

  async function reopenListing(property: PropertySummary) {
    if (!reopening || actionInFlight.current) return;
    setActionError(null);
    let request;
    try {
      request = reopenRequest(property, reopening.reason);
    } catch (error) {
      setActionError({ id: property.id, message: errorMessage(error) });
      return;
    }
    actionInFlight.current = true;
    setActionBusy(true);
    onBusyChange(true);
    try {
      await readResponse(await authFetch(request.path, request.init));
      setReopening(null);
      setSuccess("Listing reopened as a draft. Customers will not see it until it is approved again.");
      setRefresh((value) => value + 1);
    } catch (error) {
      setActionError({ id: property.id, message: errorMessage(error) });
    } finally {
      actionInFlight.current = false;
      setActionBusy(false);
      onBusyChange(false);
    }
  }

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    async function load() {
      setLoading(true);
      setListError("");
      try {
        const response = await authFetch("/staff/properties", {
          signal: controller.signal,
        });
        const data: unknown = await readResponse(response);
        if (!Array.isArray(data) || !data.every(isProperty))
          throw new Error("The server returned an invalid property list.");
        if (active) setProperties(data);
      } catch (error) {
        if (active) setListError(errorMessage(error));
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [authFetch, refresh]);

  return (
    <View style={s.workspace}>
      <Text style={s.heading}>
        {role === "admin" ? "Property workspace" : "My properties"}
      </Text>
      <Text style={s.muted}>
        {role === "admin"
          ? "View the latest 100 property records from your team."
          : "View your latest 100 property records."}
      </Text>
      {success ? (
        <Text style={s.success} accessibilityLiveRegion="polite">
          {success}
        </Text>
      ) : null}
      {!editor ? (
        <View style={s.actions}>
          <Pressable
            accessibilityRole="button"
            style={s.button}
            disabled={actionBusy || Boolean(review || mediaDraft)}
            onPress={() => {
              setSuccess("");
              setEditor({ id: null });
            }}
          >
            <Text style={s.buttonText}>+ Add property</Text>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            disabled={loading || actionBusy || Boolean(mediaDraft)}
            style={[s.secondary, loading && s.disabled]}
            onPress={() => {
              setReview(null);
              setActionError(null);
              setRefresh((value) => value + 1);
            }}
          >
            <Text style={s.secondaryText}>Refresh list</Text>
          </Pressable>
        </View>
      ) : (
        <PropertyDraftForm
          key={editor.id || "new"}
          authFetch={authFetch}
          propertyId={editor.id}
          onBusyChange={onBusyChange}
          onCancel={() => setEditor(null)}
          onSaved={() => {
            setSuccess(
              editor.id
                ? "Draft changes saved successfully."
                : "Property draft saved successfully.",
            );
            setEditor(null);
            setRefresh((value) => value + 1);
          }}
        />
      )}
      <Text style={s.heading}>Saved properties</Text>
      {loading ? (
        <ActivityIndicator color="#355E4B" />
      ) : listError ? (
        <Text style={s.error} accessibilityRole="alert">
          {listError}
        </Text>
      ) : properties.length === 0 ? (
        <Text style={s.muted}>
          No properties yet. Add your first property draft.
        </Text>
      ) : (
        properties.map((property) => (
          <View key={property.id} style={s.panel}>
            <Text style={s.badge}>
              {property.status.toUpperCase()} ·{" "}
              {property.availability.toUpperCase()}
            </Text>
            <Text style={s.propertyTitle}>{property.title}</Text>
            <Text style={s.price}>
              {property.price === null
                ? "Price not entered"
                : `₹${property.price.toLocaleString("en-IN")}`}
            </Text>
            <Text style={s.muted}>
              {[property.locality, property.city].filter(Boolean).join(", ") ||
                "Location not entered"}
            </Text>
            <Text style={s.muted}>
              {property.property_type.replace(/_/g, " ")}
            </Text>
            {property.status === "draft" && property.correction_reason ? (
              <Text style={s.error} accessibilityLabel={`Correction needed: ${property.correction_reason}`}>
                Correction needed: {property.correction_reason}
              </Text>
            ) : null}
            {property.status === "draft" ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`Edit draft: ${property.title}`}
                disabled={Boolean(editor || review || mediaDraft) || actionBusy}
                style={[s.secondary, Boolean(editor) && s.disabled]}
                onPress={() => {
                  setSuccess("");
                  setEditor({ id: property.id });
                }}
              >
                <Text style={s.secondaryText}>Edit draft</Text>
              </Pressable>
            ) : null}
            {enquiryProperty === property.id ? (
              <PropertyEnquiries propertyId={property.id} authFetch={authFetch} onClose={() => setEnquiryProperty(null)} />
            ) : (
              // Every status: a listing reopened for edits (draft or submitted again)
              // keeps the enquiries it received while it was public.
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`Consultation enquiries for ${property.title}`}
                style={s.secondary}
                onPress={() => setEnquiryProperty(property.id)}
              >
                <Text style={s.secondaryText}>Consultation enquiries</Text>
              </Pressable>
            )}
            {mediaDraft?.id === property.id ? (
              <>
                <PropertyMedia
                  propertyId={property.id}
                  version={mediaDraft.version}
                  authFetch={authFetch}
                  onBusyChange={(busy) => {
                    setMediaBusy(busy);
                    onBusyChange(busy);
                  }}
                  editable
                />
                <Pressable
                  accessibilityRole="button"
                  style={s.secondary}
                  disabled={mediaBusy}
                  onPress={() => {
                    setMediaDraft(null);
                    setRefresh((value) => value + 1);
                  }}
                >
                  <Text style={s.secondaryText}>Close photos</Text>
                </Pressable>
              </>
            ) : property.status === "draft" ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`Manage photos for ${property.title}`}
                style={s.secondary}
                disabled={Boolean(editor || review || mediaDraft) || actionBusy}
                onPress={() => setMediaDraft(property)}
              >
                <Text style={s.secondaryText}>Manage photos</Text>
              </Pressable>
            ) : null}
            {property.status === "draft" ? (
              <Pressable
                accessibilityRole="button"
                disabled={Boolean(editor || review || mediaDraft) || actionBusy}
                style={s.secondary}
                onPress={() => void listingAction(property, "submit")}
              >
                <Text style={s.secondaryText}>Submit for review</Text>
              </Pressable>
            ) : null}
            {role === "admin" && property.status === "submitted" && review?.id !== property.id ? (
              <Pressable
                accessibilityRole="button"
                disabled={Boolean(editor || review || mediaDraft) || actionBusy}
                style={s.secondary}
                onPress={() => void listingAction(property, "review")}
              >
                <Text style={s.secondaryText}>Review listing</Text>
              </Pressable>
            ) : null}
            {canReopen(role, property) && reopening?.id !== property.id ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`Reopen for edits: ${property.title}`}
                disabled={Boolean(editor || review || mediaDraft || reopening || availabilityChange) || actionBusy}
                style={s.secondary}
                onPress={() => {
                  setSuccess("");
                  setActionError(null);
                  setReopening({ id: property.id, reason: "" });
                }}
              >
                <Text style={s.secondaryText}>Reopen for edits</Text>
              </Pressable>
            ) : null}
            {reopening?.id === property.id ? (
              <View style={s.panel} accessibilityLabel="Confirm reopening this listing">
                <Text style={s.propertyTitle}>Reopen “{property.title}” for edits?</Text>
                <Text style={s.error}>{REOPEN_WARNING}</Text>
                <Text style={s.label}>Reason (saved in the audit log)</Text>
                <TextInput
                  accessibilityLabel="Reason for reopening"
                  style={[s.input, s.multiline]}
                  multiline
                  maxLength={REOPEN_REASON_MAX}
                  editable={!actionBusy}
                  placeholder="For example: add new photos and walkthrough"
                  value={reopening.reason}
                  onChangeText={(reason) => setReopening({ id: property.id, reason })}
                />
                <View style={s.actions}>
                  <Pressable
                    accessibilityRole="button"
                    style={s.secondary}
                    disabled={actionBusy}
                    onPress={() => {
                      setReopening(null);
                      setActionError(null);
                    }}
                  >
                    <Text style={s.secondaryText}>Keep it published</Text>
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    style={[s.button, actionBusy && s.disabled]}
                    disabled={actionBusy}
                    onPress={() => void reopenListing(property)}
                  >
                    <Text style={s.buttonText}>Reopen as draft</Text>
                  </Pressable>
                </View>
              </View>
            ) : null}
            {availabilityChange?.id !== property.id
              ? availabilityActions(role, property).map((action) => (
                <Pressable
                  key={action.target}
                  accessibilityRole="button"
                  accessibilityLabel={`${action.label}: ${property.title}`}
                  disabled={Boolean(editor || review || mediaDraft || reopening || availabilityChange) || actionBusy}
                  style={s.secondary}
                  onPress={() => {
                    setSuccess("");
                    setActionError(null);
                    setAvailabilityChange({ id: property.id, ...action, reason: "" });
                  }}
                >
                  <Text style={s.secondaryText}>{action.label}</Text>
                </Pressable>
              ))
              : null}
            {availabilityChange?.id === property.id ? (
              <View style={s.panel} accessibilityLabel="Confirm availability change">
                <Text style={s.propertyTitle}>{availabilityChange.label}: “{property.title}”</Text>
                <Text style={s.error}>{availabilityChange.warning}</Text>
                <Text style={s.label}>Reason (saved in the audit log)</Text>
                <TextInput
                  accessibilityLabel="Reason for the availability change"
                  style={[s.input, s.multiline]}
                  multiline
                  maxLength={REOPEN_REASON_MAX}
                  editable={!actionBusy}
                  placeholder={availabilityChange.target === "available" ? "For example: sale fell through" : "For example: owner confirmed the sale"}
                  value={availabilityChange.reason}
                  onChangeText={(reason) => setAvailabilityChange({ ...availabilityChange, reason })}
                />
                <View style={s.actions}>
                  <Pressable
                    accessibilityRole="button"
                    style={s.secondary}
                    disabled={actionBusy}
                    onPress={() => {
                      setAvailabilityChange(null);
                      setActionError(null);
                    }}
                  >
                    <Text style={s.secondaryText}>Cancel</Text>
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    style={[s.button, actionBusy && s.disabled]}
                    disabled={actionBusy}
                    onPress={() => void changeAvailability(property)}
                  >
                    <Text style={s.buttonText}>{availabilityChange.label}</Text>
                  </Pressable>
                </View>
              </View>
            ) : null}
            {actionError?.id === property.id ? (
              <Text style={s.error} accessibilityRole="alert">
                {actionError.message}
              </Text>
            ) : null}
            {review?.id === property.id ? (
              <View style={s.panel}>
                <Text style={s.propertyTitle}>Customer listing preview</Text>
                <Text style={s.muted}>{review.title}</Text>
                <Text style={s.muted}>{review.locality}, {review.city}</Text>
                <Text style={s.muted}>₹{review.price?.toLocaleString("en-IN")} · {review.area_sqft} sq ft</Text>
                <Text style={s.muted}>
                  {review.property_type.replace(/_/g, " ")}
                  {review.property_type !== "plot" ? ` · ${review.bedrooms} BHK` : ""}
                </Text>
                <Text style={s.muted}>
                  {review.listing_consent ? "Owner consent recorded" : "Owner consent missing"}
                </Text>
                {review.builder_name ? <Text style={s.muted}>Builder: {review.builder_name}</Text> : null}
                {review.construction_status && review.construction_status !== "unknown" ? (
                  <Text style={s.muted}>Construction: {review.construction_status.replace(/_/g, " ")}</Text>
                ) : null}
                <Text style={s.muted}>
                  {!review.rera_number
                    ? "RERA: not recorded"
                    : review.rera_source === "document_checked"
                      ? `RERA ${review.rera_number}: verified from documents`
                      : `RERA ${review.rera_number}: not verified (customers won't see this number)`}
                </Text>
                {review.rera_number ? (
                  <Pressable
                    accessibilityRole="button"
                    style={s.secondary}
                    disabled={actionBusy}
                    onPress={() => void verifyRera(review.rera_source !== "document_checked")}
                  >
                    <Text style={s.secondaryText}>
                      {review.rera_source === "document_checked"
                        ? "Remove RERA verification"
                        : "I checked the documents: mark RERA verified"}
                    </Text>
                  </Pressable>
                ) : null}
                <PropertyMedia
                  propertyId={review.id}
                  version={review.version}
                  authFetch={authFetch}
                  onBusyChange={onBusyChange}
                />
                <Pressable
                  accessibilityRole="button"
                  style={s.button}
                  disabled={actionBusy || !review.listing_consent}
                  onPress={() => void listingAction(review, "approve")}
                >
                  <Text style={s.buttonText}>Approve and publish</Text>
                </Pressable>
                {returnReason === null ? (
                  <Pressable
                    accessibilityRole="button"
                    style={s.secondary}
                    disabled={actionBusy}
                    onPress={() => {
                      setActionError(null);
                      setReturnReason("");
                    }}
                  >
                    <Text style={s.secondaryText}>Return to draft</Text>
                  </Pressable>
                ) : (
                  <View style={s.panel} accessibilityLabel="Confirm returning this listing">
                    <Text style={s.muted}>{RETURN_NOTE}</Text>
                    <Text style={s.label}>What needs correcting? (saved in the audit log)</Text>
                    <TextInput
                      accessibilityLabel="Correction reason"
                      style={[s.input, s.multiline]}
                      multiline
                      maxLength={REOPEN_REASON_MAX}
                      editable={!actionBusy}
                      placeholder="For example: price does not match the owner document"
                      value={returnReason}
                      onChangeText={setReturnReason}
                    />
                    <View style={s.actions}>
                      <Pressable
                        accessibilityRole="button"
                        style={s.secondary}
                        disabled={actionBusy}
                        onPress={() => {
                          setReturnReason(null);
                          setActionError(null);
                        }}
                      >
                        <Text style={s.secondaryText}>Cancel</Text>
                      </Pressable>
                      <Pressable
                        accessibilityRole="button"
                        style={[s.button, actionBusy && s.disabled]}
                        disabled={actionBusy}
                        onPress={() => void returnListing(review)}
                      >
                        <Text style={s.buttonText}>Return to agent</Text>
                      </Pressable>
                    </View>
                  </View>
                )}
                <Pressable
                  accessibilityRole="button"
                  style={s.secondary}
                  disabled={actionBusy}
                  onPress={() => setReview(null)}
                >
                  <Text style={s.secondaryText}>Close review</Text>
                </Pressable>
              </View>
            ) : null}
          </View>
        ))
      )}
    </View>
  );
}
