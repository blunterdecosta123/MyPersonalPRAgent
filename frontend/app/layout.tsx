import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = { title: "RepoLens", description: "Ask questions about your repositories" };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
