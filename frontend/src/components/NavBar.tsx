"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { ChartCandlestick, Flame, LogOut, Menu, Moon, Sun, X } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { useTheme } from "@/lib/theme";
import { cx } from "./ui";

const LINKS = [
  { href: "/play", label: "Play" },
  { href: "/lab", label: "Strategy Lab" },
  { href: "/leaderboard", label: "Leaderboard" },
  { href: "/profile", label: "Profile" },
];

export function Logo() {
  return (
    <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight">
      <span className="grid h-8 w-8 place-items-center rounded-lg bg-accent/15 text-accent ring-1 ring-accent/40">
        <ChartCandlestick size={18} />
      </span>
      <span className="text-[15px]">Chart<span className="text-accent">Arena</span></span>
    </Link>
  );
}

export function NavBar() {
  const { user, logout } = useAuth();
  const { theme, toggle } = useTheme();
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const links = user?.is_admin ? [...LINKS, { href: "/admin", label: "Admin" }] : LINKS;
  return (
    <header className="sticky top-0 z-40 border-b border-line bg-bg/85 backdrop-blur">
      <div className="mx-auto flex h-14 max-w-[1600px] items-center gap-6 px-4">
        <Logo />
        <nav className="hidden items-center gap-1 md:flex">
          {links.map((l) => (
            <Link key={l.href} href={l.href}
              className={cx("rounded-md px-3 py-1.5 text-sm transition", path?.startsWith(l.href) ? "bg-panel-2 text-text" : "text-muted hover:text-text")}>
              {l.label}
            </Link>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-2">
          {user && (
            <div className="hidden items-center gap-3 text-xs text-muted sm:flex">
              <span className="flex items-center gap-1" title="Daily streak"><Flame size={14} className="text-warn" /><span className="num">{user.current_streak}</span></span>
              <span className="num" title="Experience points">{user.xp.toLocaleString()} XP</span>
              <span className="rounded-md border border-line-2 px-2 py-0.5 text-text">{user.rank}</span>
            </div>
          )}
          <button onClick={toggle} aria-label="Toggle theme" className="grid h-9 w-9 place-items-center rounded-lg text-muted hover:bg-panel-2 hover:text-text">
            {theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}
          </button>
          {user ? (
            <button onClick={logout} aria-label="Log out" className="hidden h-9 items-center gap-1 rounded-lg px-2 text-sm text-muted hover:bg-panel-2 hover:text-text md:flex">
              <LogOut size={16} /> <span className="hidden lg:inline">{user.username}</span>
            </button>
          ) : (
            <div className="hidden gap-2 md:flex">
              <Link href="/login" className="rounded-lg px-3 py-1.5 text-sm text-muted hover:text-text">Log in</Link>
              <Link href="/signup" className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-white">Sign up</Link>
            </div>
          )}
          <button className="grid h-9 w-9 place-items-center rounded-lg text-muted md:hidden" onClick={() => setOpen(!open)} aria-label="Menu">
            {open ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>
      </div>
      {open && (
        <nav className="border-t border-line px-4 py-2 md:hidden" onClick={() => setOpen(false)}>
          {links.map((l) => (
            <Link key={l.href} href={l.href} className="block rounded-md px-2 py-2 text-sm text-muted hover:text-text">{l.label}</Link>
          ))}
          {user ? (
            <button onClick={logout} className="block w-full rounded-md px-2 py-2 text-left text-sm text-muted">Log out ({user.username})</button>
          ) : (
            <>
              <Link href="/login" className="block rounded-md px-2 py-2 text-sm text-muted">Log in</Link>
              <Link href="/signup" className="block rounded-md px-2 py-2 text-sm text-accent">Sign up</Link>
            </>
          )}
        </nav>
      )}
    </header>
  );
}
