"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useAuth } from "@/lib/auth";
import { Button, ErrorBox } from "./ui";
import { Logo } from "./NavBar";

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const { login, signup } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") await login(email, password);
      else await signup(email, username, password);
      const next = params.get("next");
      router.replace(next && next.startsWith("/") ? next : "/play");
    } catch (err: any) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const input = "h-11 w-full rounded-lg border border-line-2 bg-panel-2 px-3 text-sm outline-none transition focus:border-accent";
  return (
    <div className="grid min-h-[calc(100vh-3.5rem)] place-items-center px-4 py-10">
      <form onSubmit={submit} className="w-full max-w-sm animate-rise space-y-4 rounded-2xl border border-line bg-panel p-6">
        <Logo />
        <div>
          <h1 className="text-xl font-semibold">{mode === "login" ? "Welcome back" : "Create your trader profile"}</h1>
          <p className="mt-1 text-sm text-muted">{mode === "login" ? "Log in to continue your streak." : "Free forever for daily challenges. No real money involved."}</p>
        </div>
        <label className="block space-y-1 text-sm"><span className="text-muted">Email</span>
          <input className={input} type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        {mode === "signup" && (
          <label className="block space-y-1 text-sm"><span className="text-muted">Username</span>
            <input className={input} required minLength={3} maxLength={24} pattern="[A-Za-z0-9_\-]+" title="Letters, numbers, - and _" value={username} onChange={(e) => setUsername(e.target.value)} /></label>
        )}
        <label className="block space-y-1 text-sm"><span className="text-muted">Password</span>
          <input className={input} type="password" required minLength={mode === "signup" ? 8 : 1} autoComplete={mode === "login" ? "current-password" : "new-password"} value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        {error && <ErrorBox message={error} />}
        <Button type="submit" className="w-full" disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Log in" : "Create account"}</Button>
        <p className="text-center text-sm text-muted">
          {mode === "login" ? <>New here? <Link className="text-accent" href="/signup">Create an account</Link></> : <>Already registered? <Link className="text-accent" href="/login">Log in</Link></>}
        </p>
      </form>
    </div>
  );
}
