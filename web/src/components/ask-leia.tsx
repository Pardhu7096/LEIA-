"use client";
import { ContactLeia } from "./contact-leia";
import { vizagSearch } from "@/lib/vizag-search";
import { searchPublic } from "@/lib/search-public";
import type { PropertyFilters } from "@/lib/property-filters";
import { AreaMap } from "@/components/area-map";
import { listingAnswer, type ListingFacts } from "@/lib/listing-answer";
import { Arrow } from "@/components/arrow";

import Link from "next/link";
import { useRef, useState, type FormEvent } from "react";
import { formatPrice } from "@/lib/property-display";

type Match = { id: string; title: string; price: number | null; location: string };
type Turn = { id: number; question: string; reply: string; properties: Match[]; more?: string; map?: string };

export function AskLeia({ phone = null, publicSearch = false, origin, consultations = false, listing }: {
  phone?: string | null;
  publicSearch?: boolean;
  origin: string;
  consultations?: boolean;
  listing?: ListingFacts;
}) {
  const [search, setSearch] = useState(false);
  const current = search ? undefined : listing;
  const [question, setQuestion] = useState("");
  const nextTurn = useRef(0);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [mode, setMode] = useState<"guest" | "login" | "register" | "member">("guest");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const token = useRef("");
  const conversation = useRef("");
  const filters = useRef<PropertyFilters>({});
  const input = useRef<HTMLInputElement>(null);
  const thread = useRef<HTMLDivElement>(null);
  const signed = mode === "member";

  function clear() {
    setTurns([]);
    conversation.current = "";
    filters.current = {};
    setError("");
    setQuestion("");
  }

  async function post(path: string, data: object, bearer = "") {
    if (!/^(https:\/\/[a-z0-9.-]+(:\d+)?|http:\/\/(localhost|127\.0\.0\.1):\d+)$/i.test(origin))
      throw new Error("Search is unavailable. Please browse properties.");
    const response = await fetch(origin + path, {
      method: "POST",
      redirect: "error",
      cache: "no-store",
      signal: AbortSignal.timeout(35000),
      credentials: path.startsWith("/auth/") ? "include" : "omit",
      headers: {
        "Content-Type": "application/json",
        "X-LEIA-CSRF": "1",
        ...(bearer ? { Authorization: "Bearer " + bearer } : {}),
      },
      body: JSON.stringify(data),
    });
    if (response.status === 429) throw new Error("Too many requests. Please try again later.");
    if (response.status === 401 && bearer) {
      token.current = "";
      clear();
      setMode("login");
      throw new Error("Session expired. Sign in again.");
    }
    if (response.status === 401) throw new Error("Check your email and password.");
    if (response.status === 409) throw new Error("Unable to register. Try signing in.");
    if (!response.ok) throw new Error("Couldn’t complete that request. Please try again.");
    return response.json();
  }

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(
        e instanceof Error && e.constructor === Error
          ? e.message
          : "Connection interrupted. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  function authenticate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void run(async () => {
      const credentials = { email: form.get("email"), password: form.get("password") };
      if (mode === "register") {
        await post("/auth/register", { ...credentials, name: form.get("name") });
        setMode("login");
      }
      const session = await post("/auth/login", credentials);
      if (!session.access_token) throw new Error("Sign in again.");
      token.current = session.access_token;
      clear();
      setMode("member");
    });
  }

  function addTurn(turn: Omit<Turn, "id">) {
    const item = { ...turn, id: nextTurn.current++ };
    setTurns((previous) => [...previous.slice(-9), item]);
  }

  function showMap(message: string, location: string) {
    if (mode === "login" || mode === "register") setMode("guest");
    setError("");
    addTurn({ question: message, reply: "Area map — " + location, properties: [], map: location });
    requestAnimationFrame(() => {
      const last = thread.current?.lastElementChild;
      last?.scrollIntoView({ block: "nearest" });
      last?.querySelector("button")?.focus({ preventScroll: true });
    });
  }

  function ask(value: string) {
    const message = value.trim();
    if (!message) return;
    if (current?.location.trim() && /\bmaps?\b|మ్యాప్/i.test(message)) {
      showMap(message, current.location);
      setQuestion("");
      return;
    }
    void run(async () => {
      if (current) {
        const reply = listingAnswer(message, current);
        addTurn({ question: message, reply, properties: [] });
      } else if (publicSearch) {
        const parsed = vizagSearch(message, filters.current);
        if (!parsed) {
          addTurn({question: message, reply: "Try a search like “2 BHK in Vepagunta under 50 lakhs” or use Browse for more filters.", properties: []});
        } else {
          const result = await searchPublic(parsed);
          filters.current = parsed;
          addTurn({question: message, ...result});
        }
      } else {
        if (signed && !conversation.current) {
          conversation.current = (await post("/conversations", {}, token.current)).id;
          if (!conversation.current) throw new Error("Couldn’t open a conversation.");
        }
        const result = signed
          ? await post("/chat", { message, conversation_id: conversation.current }, token.current)
          : await post("/guest-search", { message, filters: filters.current });
        if (typeof result.reply !== "string" || !Array.isArray(result.properties))
          throw new Error("Unexpected search response.");
        filters.current = result.filters || {};
        addTurn({ question: message, reply: result.reply, properties: result.properties });
      }
      setQuestion("");
      requestAnimationFrame(() => {
        thread.current?.lastElementChild?.scrollIntoView({ block: "nearest" });
        input.current?.focus({ preventScroll: true });
      });
    });
  }

  return (
    <section
      id="ask"
      aria-label="Ask LEIA"
      tabIndex={-1}
      className={listing ? "rounded-2xl border border-line bg-surface p-5 scroll-mt-6" : "relative mx-auto -mt-10 sm:-mt-8 max-w-4xl rounded-3xl border border-line bg-surface p-5 sm:p-8 shadow-[0_12px_36px_#123d3010] scroll-mt-6"}
    >
      {listing?.location.trim() && (
        <form id="ask-leia-map" onSubmit={(event) => {
          event.preventDefault();
          showMap("Show this property’s area", listing.location);
        }} />
      )}
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <h2 className="font-display text-3xl">
          <span className="text-[#a15e29]">✦</span> {listing ? "Ask LEIA" : "Hi, I’m LEIA."}
        </h2>
        <div className="flex flex-wrap gap-4 text-sm font-semibold text-brand">
          {listing && (
            <button disabled={busy} onClick={() => {
              clear();
              setSearch(!search);
              if (!signed) setMode("guest");
            }}>
              {search ? "Ask about this property" : "Search other homes"}
            </button>
          )}
          {!!turns.length && (
            <button disabled={busy} onClick={clear}>
              {current ? "Clear chat" : "New search"}
            </button>
          )}
          {!publicSearch && (!current || signed) && <button
            disabled={busy}
            onClick={() => {
              setError("");
              if (signed)
                void run(async () => {
                  await post("/auth/logout", {});
                  token.current = "";
                  clear();
                  setMode("guest");
                });
              else setMode(mode === "guest" ? "login" : "guest");
            }}
          >
            {signed ? "Sign out" : mode === "guest" ? "Sign in" : "Back to search"}
          </button>}
          {current && <a href="#nearby-places" className="underline">Nearby places</a>}
        </div>
      </div>
      {mode === "login" || mode === "register" ? (
        <form onSubmit={authenticate} className="grid gap-3 mt-4">
          <p>Customer account · Signed-in conversations are saved.</p>
          {mode === "register" && (
            <label>
              Name
              <input
                name="name"
                autoComplete="name"
                required
                maxLength={100}
                className="form-control w-full"
              />
            </label>
          )}
          <label>
            Email
            <input type="email" name="email" required autoComplete="email" className="form-control w-full" />
          </label>
          <label>
            Password{mode === "register" && " (12 characters minimum)"}
            <input
              name="password"
              type="password"
              autoComplete={mode === "register" ? "new-password" : "current-password"}
              minLength={mode === "register" ? 12 : 1}
              maxLength={128}
              required
              className="form-control w-full"
            />
          </label>
          <button disabled={busy} className="primary-action">
            {mode === "login" ? "Sign in" : "Create account"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setError("");
              setMode(mode === "login" ? "register" : "login");
            }}
          >
            {mode === "login" ? "Create a customer account" : "Already registered? Sign in"}
          </button>
        </form>
      ) : (
        <>
          {current ? (
            <p className="mt-2 [overflow-wrap:anywhere] text-sm text-muted">
              Ask about <strong>{current.title}</strong>. Answers use this listing only.
            </p>
          ) : <p className="mt-2 text-muted">
            {signed
              ? "Your conversation is saved. Ask about a home or compare results."
              : "Search by locality, budget or bedrooms. Try “Vepagunta lo 50 lakhs lopu 2 BHK”."}
          </p>}
          <div role="log" ref={thread} className="max-h-96 overflow-auto [overflow-wrap:anywhere]">
            {turns.map((turn) => (
              <div key={turn.id} className="py-3">
                <p className="ml-auto w-fit max-w-[90%] rounded-2xl bg-brand text-white px-4 py-2">
                  {turn.question}
                </p>
                <p className="whitespace-pre-line my-3">{turn.reply}</p>
                {turn.more && <Link className="underline text-brand" href={turn.more}>View all matches</Link>}
                {turn.map && <AreaMap location={turn.map} open />}
                {turn.properties.map((home) => (
                  <div key={home.id} className="bg-mint rounded-xl p-3 mt-2 flex flex-wrap items-center justify-between gap-3">
                    <Link prefetch={false} className="min-w-0 break-words" href={"/properties/" + encodeURIComponent(home.id)}>
                      <strong>{home.title} <Arrow /></strong>{" "}
                      · {home.location} {typeof home.price === "number" && formatPrice(home.price)}
                    </Link>
                    {consultations && (
                      <Link
                        prefetch={false}
                        className="secondary-action text-sm"
                        aria-label={"Request a consultation for " + home.title}
                        href={"/properties/" + encodeURIComponent(home.id) + "#consultation"}
                      >
                        Request a consultation
                      </Link>
                    )}
                    {home.location?.trim() && <AreaMap location={home.location} />}
                  </div>
                ))}
              </div>
            ))}
          </div>
          <form
            className="flex gap-2 mt-4"
            onSubmit={(e) => {
              e.preventDefault();
              ask(question);
            }}
          >
            <input
              aria-label="Ask LEIA"
              ref={input}
              value={question}
              disabled={busy}
              onChange={(e) => setQuestion(e.target.value)}
              className="form-control flex-1 min-w-0"
              placeholder={current ? "Price entha?" : "2 BHK in Pendurthi"}
              maxLength={320}
              required
            />
            <button disabled={busy} className="primary-action px-4" aria-label="Send question">
              Ask <Arrow />
            </button>
          </form>
          <div className="flex flex-wrap mt-3 gap-2">
            {(current ? ["Price", "Area", "Facing", "Amenities", "Overview", ...(current.location.trim() ? ["Map"] : [])] : ["Show all properties", "Under 50 lakhs", "East facing", "పెందుర్తి లో 2 BHK"]).map((q) => (
              <button
                className="text-sm text-brand border border-line rounded-full px-3 py-2 hover:bg-mint"
                key={q}
                disabled={busy}
                onClick={() => ask(q)}
              >
                {q}
              </button>
            ))}
          </div>
        </>
      )}
      {publicSearch && !current && (
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
          <p className="text-sm text-muted">Want help finding a home or arranging a visit?</p>
          <ContactLeia phone={phone} />
        </div>
      )}
      {busy && (
        <p role="status" className="mt-3">
          One moment…
        </p>
      )}
      {error && (
        <p role="alert" className="mt-3 text-red-800">
          {error}
        </p>
      )}
    </section>
  );
}
