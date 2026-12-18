"use client";

import { AuthProvider } from "@/lib/auth";
import { ThemeProvider } from "@/lib/theme";
import { NavBar } from "@/components/NavBar";

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider>
      <AuthProvider>
        <NavBar />
        <main className="flex-1">{children}</main>
      </AuthProvider>
    </ThemeProvider>
  );
}
