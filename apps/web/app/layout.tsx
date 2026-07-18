import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "Cortea | Fraud Auditor",
  description: "Evidence-first multi-agent fraud investigation",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
