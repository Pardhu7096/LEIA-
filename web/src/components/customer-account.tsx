"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";

type Profile = { name: string; email: string };
type Credentials = { name?: string; email: string; password: string };
type Session = {
  user: Profile | null;
  checking: boolean;
  problem: string;
  authenticate: (fields: Credentials) => Promise<void>;
  signOut: () => Promise<void>;
  forget: () => void;
  retry: () => void;
};
const Account = createContext<Session | null>(null);
const key = "leia.web.session.present";
function announce(present: boolean) {
  try {
    if (present) localStorage.setItem(key, crypto.randomUUID());
    else localStorage.removeItem(key);
  } catch { /* A browser may block storage. Never store credentials here. */ }
}
function mayHaveSession() {
  try { return !!localStorage.getItem(key); } catch { return true; }
}
async function serialize<T>(fn: () => Promise<T>): Promise<T> {
  return navigator.locks ? navigator.locks.request("leia-session", fn) : fn();
}

async function request(path: "register" | "login" | "refresh" | "logout" | "me", fields?: Credentials, token?: string) {
  const response = await fetch("/auth/" + path, {
    method: path === "me" ? "GET" : "POST", credentials: "same-origin",
    cache: "no-store", redirect: "error", signal: AbortSignal.timeout(20000),
    headers: { "X-LEIA-CSRF": "1", ...(fields && {"Content-Type":"application/json"}),
      ...(token && {Authorization:"Bearer " + token}) },
    body: fields ? JSON.stringify(fields) : undefined,
  });
  if (response.status === 401 && path === "refresh") return null;
  if (response.status === 401 && path === "login") throw new Error("Check your email and password and try again.");
  if (response.status === 409) throw new Error("Couldn’t create this account. If you already have one, sign in.");
  if (response.status === 422) throw new Error("Check the email address and required fields.");
  if (response.status === 429) throw new Error("Too many attempts. Please wait before trying again.");
  if (!response.ok) throw new Error("Account service unavailable. Please try again shortly.");
  return response.json();
}

async function identify(fields?: Credentials) {
  const session = fields ? await request("login", fields) : await request("refresh");
  if (!session) return null;
  if (!session.access_token) throw new Error("Please sign in again.");
  const profile = await request("me", undefined, session.access_token);
  if (typeof profile.name !== "string" || typeof profile.email !== "string") throw new Error("Profile unavailable.");
  return {name:profile.name as string, email:profile.email as string};
}

export function useAccount() {
  const session = useContext(Account);
  if (!session) throw new Error("Missing account provider");
  return session;
}

export function AccountProvider({children}: {children: ReactNode}) {
  const [user,setUser] = useState<Profile | null>(null);
  const [checking,setChecking] = useState(true);
  const [problem,setProblem] = useState("");
  const [revision,setRevision] = useState(0);
  const generation = useRef(0);

  useEffect(() => {
    let disposed = false;
    const sync = () => {
      const id = ++generation.current;
      setChecking(true);
      setUser(null);
      setProblem("");
      void serialize(async () => mayHaveSession() ? identify() : null).then(profile => {
        if (disposed || id !== generation.current) return;
        if (!profile) announce(false);
        setUser(profile);
      }).catch(() => {
        if (!disposed && id === generation.current) setProblem("Couldn’t verify your session. Retry or sign out.");
      }).finally(() => { if (!disposed && id === generation.current) setChecking(false); });
    };
    const storage = (e: StorageEvent) => { if (e.key === key || e.key === null) sync(); };
    const restore = (e: PageTransitionEvent) => { if (e.persisted) sync(); };
    window.addEventListener("storage",storage);
    window.addEventListener("pageshow",restore);
    const timer = setTimeout(sync,0);
    return () => {
      disposed = true;
      clearTimeout(timer);
      window.removeEventListener("storage",storage);
      window.removeEventListener("pageshow",restore);
    };
  },[revision]);

  function forget() {
    generation.current++;
    announce(false);
    setUser(null);
    setProblem("");
    setChecking(false);
  }
  async function authenticate({name,email,password}: Credentials) {
    await serialize(async () => {
      if (name !== undefined) await request("register",{name,email,password});
      try {
        const profile = await identify({email,password});
        if (!profile) throw new Error("Please sign in again.");
        announce(true);
        setUser(profile);
        setProblem("");
      } catch (e) {
        if (name !== undefined) throw new Error("Account created. Please sign in with your new password.");
        throw e;
      }
    });
  }
  async function signOut() {
    await serialize(async () => { await request("logout"); forget(); });
  }
  return <Account.Provider value={{user,checking,problem,authenticate,signOut,forget,retry:()=>setRevision(v=>v+1)}}>{children}</Account.Provider>;
}

export function AccountNav() {
  const {user,checking,problem} = useAccount();
  if (checking || user || problem) return <Link className="primary-action" href="/profile">{checking ? "Account" : "My Profile"}</Link>;
  return <>
    <Link href="/sign-in" className="inline-flex min-h-11 items-center text-sm font-semibold text-brand">Sign In</Link>
    <Link href="/sign-up" className="primary-action">Sign Up</Link>
  </>;
}

export function AccountPage({mode}: {mode:"login"|"register"|"profile"}) {
  const {user,checking,problem,authenticate,signOut,retry} = useAccount();
  const router = useRouter();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [show,setShow] = useState(false);
  const register = mode === "register";
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || checking) return;
    const data = new FormData(event.currentTarget);
    const name = String(data.get("name") || "").trim();
    if (register && !name) { setError("Please enter your name."); return; }
    setBusy(true);
    setError("");
    try {
      await authenticate({email:String(data.get("email")).trim(),password:String(data.get("password")), ...(register && {name})});
      router.replace("/profile");
    } catch (e) {
      setError(e instanceof Error && e.constructor === Error ? e.message : "Connection interrupted. Please try again.");
    } finally { setBusy(false); }
  }
  async function leave() {
    setBusy(true);
    setError("");
    try { await signOut(); router.replace("/"); }
    catch { setError("Sign out was not confirmed. Reconnect and try again."); }
    finally { setBusy(false); }
  }
  return (
    <section className="mx-auto max-w-lg px-4 py-7 sm:py-14">
      <div className="state-panel space-y-5 shadow-[0_12px_36px_#123d300a]">
        <p className="text-xs font-bold tracking-[.18em] text-brand">LEIA HOMES · VIZAG</p>
        {checking ? <p role="status">Checking your session…</p> : user || problem ? <>
          <h1 className="font-display text-4xl">My Profile</h1>
          {user && <dl className="space-y-2 break-words rounded-xl bg-mint p-5">
            <dt className="text-xs font-semibold text-muted">Name</dt><dd>{user.name}</dd>
            <dt className="text-xs font-semibold text-muted">Email</dt><dd>{user.email}</dd>
          </dl>}
          {problem && <div role="alert">{problem} <button className="underline" onClick={retry}>Retry</button></div>}
          <div className="flex flex-wrap gap-3">
            <Link className="primary-action" href="/properties">Browse properties</Link>
            <button className="secondary-action" disabled={busy} onClick={leave}>{busy ? "Signing out…" : "Sign Out"}</button>
          </div>
          <Link className="block text-sm underline text-muted" href="/account-deletion">Delete your LEIA account</Link>
        </> : <>
          <h1 className="font-display text-4xl">{register ? "Create your account" : "Sign in to LEIA"}</h1>
          <p className="text-sm text-muted">{register ? "Already use the LEIA customer app? Sign in with the same email and password." : "Use your LEIA customer account to view your profile."}</p>
          <form method="post" onSubmit={submit}>
            <fieldset disabled={busy} className="grid gap-4">
              {register && <label className="font-medium">Name<input className="form-control mt-1" autoComplete="name" name="name" required maxLength={100} /></label>}
              <label className="font-medium">Email address<input className="form-control mt-1" type="email" autoComplete="username" name="email" required maxLength={254} /></label>
              <label className="font-medium">Password
                <input type={show?"text":"password"} className="form-control mt-1" name="password" autoComplete={register?"new-password":"current-password"} required minLength={register?12:1} maxLength={128} />
                {register && <span className="text-sm text-muted">Use at least 12 characters.</span>}
              </label>
              <label className="flex gap-2 text-sm"><input type="checkbox" checked={show} onChange={e=>setShow(e.target.checked)} />Show password</label>
              <button className="primary-action" type="submit">{busy ? "Please wait…" : register ? "Sign Up" : "Sign In"}</button>
            </fieldset>
          </form>
          <p className="text-sm">{register?"Already registered? ":"New to LEIA? "}<Link className="font-semibold text-brand underline" href={register?"/sign-in":"/sign-up"}>{register?"Sign In":"Sign Up"}</Link></p>
          <div className="flex flex-wrap justify-between gap-2 text-sm text-muted">
            <Link className="underline" href="/properties">Continue as guest</Link>
            <a className="underline" href="/privacy-policy">Privacy policy</a>
          </div>
        </>}
        {error && <p role="alert" className="text-red-800">{error}</p>}
      </div>
    </section>
  );
}
