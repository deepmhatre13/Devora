import type { Metadata } from "next";
import React from "react";

export const metadata: Metadata = {
  title: "Devora — AI Software Development Platform",
  description: "Generate, validate, review, and publish software safely.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body style={{ margin: 0, fontFamily: "system-ui, sans-serif" }}>
        {children}
      </body>
    </html>
  );
}
