import type { Metadata } from "next";
import "./globals.css";
import { WorkspaceShell } from "@/components/workspace";

export const metadata: Metadata = {
  title: "Codebase Whisperer",
  description: "Explore repository evidence and review the impact of Python changes.",
  icons: { icon: "/mark.svg" },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body><WorkspaceShell>{children}</WorkspaceShell></body></html>;
}
