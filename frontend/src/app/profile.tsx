import { randomUUID } from "expo-crypto";
import { router } from "expo-router";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

import { useAuth } from "../context/AuthContext";
import { styles as chatStyles } from "../styles/chat.styles";

type Profile = {
  name: string;
  email: string;
};

export default function ProfileScreen() {
  const { authFetch, logout, deleteAccount } = useAuth();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState("");
  const signOutInProgress = useRef(false);
  const deletionInProgress = useRef(false);
  const deletionReceipt = useRef<string | null>(null);
  const [showDeletion, setShowDeletion] = useState(false);
  const [password, setPassword] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [deletionError, setDeletionError] = useState("");

  const loadProfile = useEffectEvent(async (signal: AbortSignal) => {
    const response = await authFetch("/auth/me", { signal });
    if (!response.ok) throw new Error("Profile request failed.");
    return (await response.json()) as Profile;
  });

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    loadProfile(signal)
      .then((data) => {
        if (!signal.aborted) setProfile(data);
      })
      .catch(() => {
        if (!signal.aborted) {
          setLoadError("Could not load your profile. Please try again.");
        }
      });

    return () => controller.abort();
  }, [attempt]);

  async function signOut() {
    if (signOutInProgress.current || deletionInProgress.current) return;

    signOutInProgress.current = true;
    setSigningOut(true);
    setSignOutError("");

    try {
      await logout();
    } catch {
      setSignOutError("Could not sign out. Please try again.");
      signOutInProgress.current = false;
      setSigningOut(false);
    }
  }

  async function confirmDeletion() {
    if (!profile || !password || deletionInProgress.current || signOutInProgress.current) return;
    deletionInProgress.current = true;
    setDeleting(true);
    setDeletionError("");
    try {
      deletionReceipt.current ??= randomUUID();
      await deleteAccount(profile.email, password, deletionReceipt.current);
    } catch (error) {
      setDeletionError(error instanceof Error ? error.message : "Could not confirm deletion. Try again.");
    } finally {
      setPassword("");
      deletionInProgress.current = false;
      setDeleting(false);
    }
  }

  return (
    <ScrollView
      style={chatStyles.screen}
      contentContainerStyle={styles.content}
    >
      <View style={styles.card}>
        <Pressable
          onPress={() => (router.canGoBack() ? router.back() : router.replace("/"))}
          accessibilityRole="button"
          disabled={signingOut || deleting}
          style={[chatStyles.newSearchButton, styles.backButton]}
        >
          <Text style={chatStyles.newSearchText}>Back to search</Text>
        </Pressable>

        <Text accessibilityRole="header" style={styles.title}>Profile</Text>

        {profile ? (
          <View style={styles.details}>
            <Text style={styles.label}>Name</Text>
            <Text style={styles.value}>{profile.name}</Text>
            <Text style={styles.label}>Email address</Text>
            <Text style={styles.value}>{profile.email}</Text>
          </View>
        ) : loadError ? (
          <View style={styles.details}>
            <Text accessibilityRole="alert" style={styles.error}>{loadError}</Text>
            <Pressable
              onPress={() => {
                setLoadError("");
                setAttempt((value) => value + 1);
              }}
              accessibilityRole="button"
              disabled={signingOut || deleting}
              style={[chatStyles.newSearchButton, styles.backButton]}
            >
              <Text style={chatStyles.newSearchText}>Try again</Text>
            </Pressable>
          </View>
        ) : (
          <ActivityIndicator accessibilityLabel="Loading profile" color="#355E48" />
        )}

        {signOutError ? (
          <Text accessibilityRole="alert" style={styles.error}>{signOutError}</Text>
        ) : null}

        <Pressable
          onPress={signOut}
          accessibilityRole="button"
          disabled={signingOut}
          style={[styles.signOutButton, signingOut && chatStyles.buttonDisabled]}
        >
          <Text style={styles.signOutText}>
            {signingOut ? "Signing out…" : "Sign out"}
          </Text>
        </Pressable>
        {profile && showDeletion ? (
          <View style={styles.details}>
            <Text accessibilityRole="header" style={styles.label}>Delete your LEIA account</Text>
            <Text style={styles.value}>This permanently deletes your account and saved conversations and signs you out on every device.</Text>
            <TextInput
              accessibilityLabel="Current password"
              placeholder="Current password"
              autoComplete="current-password"
              editable={!deleting}
              secureTextEntry
              maxLength={128}
              value={password}
              onChangeText={setPassword}
              style={styles.deletionInput}
            />
            {deletionError ? <Text accessibilityRole="alert" style={styles.error}>{deletionError}</Text> : null}
            <Pressable accessibilityRole="button" onPress={confirmDeletion} disabled={deleting || !password}
              style={[styles.signOutButton, (deleting || !password) && chatStyles.buttonDisabled]}>
              <Text style={styles.signOutText}>{deleting ? "Deleting account…" : "Permanently delete account"}</Text>
            </Pressable>
            <Pressable accessibilityRole="button" disabled={deleting} onPress={() => {
              setShowDeletion(false);
              setPassword("");
              setDeletionError("");
            }}>
              <Text style={styles.value}>Cancel</Text>
            </Pressable>
          </View>
        ) : profile ? (
          <Pressable accessibilityRole="button" onPress={() => setShowDeletion(true)} disabled={signingOut}>
            <Text style={styles.error}>Delete account</Text>
          </Pressable>
        ) : null}
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  deletionInput: {
    borderWidth: 1,
    borderColor: "#b8b8b8",
    borderRadius: 8,
    color: "#1f2937",
    padding: 12,
  },
  content: {
    flexGrow: 1,
    justifyContent: "center",
    padding: 20,
  },
  card: {
    width: "100%",
    maxWidth: 480,
    alignSelf: "center",
    gap: 20,
    padding: 24,
    borderWidth: 1,
    borderColor: "#E3E8DF",
    borderRadius: 16,
    backgroundColor: "#FFFFFF",
  },
  backButton: {
    alignSelf: "flex-start",
  },
  title: {
    color: "#294638",
    fontSize: 26,
    fontWeight: "700",
  },
  details: {
    gap: 8,
  },
  label: {
    color: "#416C54",
    fontSize: 13,
    fontWeight: "600",
  },
  value: {
    color: "#294638",
    fontSize: 16,
    marginBottom: 6,
  },
  error: {
    color: "#963E33",
  },
  signOutButton: {
    borderRadius: 8,
    alignItems: "center",
    padding: 14,
    backgroundColor: "#355E48",
  },
  signOutText: {
    color: "#FFFFFF",
    fontWeight: "700",
  },
});
