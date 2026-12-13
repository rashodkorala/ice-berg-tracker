import type { Metadata } from "next";

import "@/styles/globals.css";

import { googleSans, googleSansCode } from "@/app/fonts";
import { Navbar } from "@/components/Navbar";
import { SiteFooter } from "@/components/SiteFooter";

export const metadata: Metadata = {
  title: "Iceberg Tracker",
  description:
    "Icebergs in the Arctic and NW Atlantic, detected by satellite radar and mapped every week from Copernicus Marine Sentinel-1 data.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${googleSans.variable} ${googleSansCode.variable}`}>
      <body className="min-h-screen">
        <div className="flex min-h-screen flex-col">
          <Navbar />
          <main id="content" className="flex flex-1 flex-col">{children}</main>
          <SiteFooter />
        </div>
      </body>
    </html>
  );
}
