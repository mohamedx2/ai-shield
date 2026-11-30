import type { Metadata, Viewport } from "next";
import { Fira_Code, Fira_Sans } from "next/font/google";
import { Nav } from "@/components/Nav";
import "./globals.css";

/**
 * Fira Sans for interface text and Fira Code for every reading. The pair was
 * drawn for screen legibility at small sizes, and Fira Code's tabular figures
 * keep counters from reflowing on refresh. next/font fetches them at build
 * time, so the running console makes no external request.
 */
const firaSans = Fira_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-fira-sans",
  display: "swap",
});

const firaCode = Fira_Code({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-fira-code",
  display: "swap",
});

export const metadata: Metadata = {
  title: "AI-Shield — Detection Console",
  description: "Live operational view of the AI-Shield detection and protection platform.",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  themeColor: "#0b1020",
  colorScheme: "dark",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr" className={`${firaSans.variable} ${firaCode.variable}`}>
      <body className="relative min-h-screen bg-ink text-fg antialiased">
        <a
          href="#main"
          className="sr-only z-50 rounded-md bg-accent px-3 py-2 text-ink focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
        >
          Aller au contenu
        </a>
        <div className="relative z-10 flex min-h-screen flex-col lg:flex-row">
          <Nav />
          <div className="flex min-w-0 flex-1 flex-col">
            <main id="main" className="mx-auto w-full max-w-[1400px] flex-1 px-4 pt-6 pb-16 sm:px-8 lg:px-10 lg:pt-10">
              {children}
            </main>
            <footer className="border-t border-line px-4 py-5 sm:px-8 lg:px-10">
              <p className="text-[0.8125rem] text-dim">
                AI-SHIELD · console de détection · liée à 127.0.0.1 · aucune donnée ne quitte cet hôte
              </p>
            </footer>
          </div>
        </div>
      </body>
    </html>
  );
}
