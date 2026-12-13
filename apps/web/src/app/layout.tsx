import type { Metadata } from "next";

import "@/styles/globals.css";

import { bigShoulders, googleSans, googleSansCode } from "@/app/fonts";
import { Navbar } from "@/components/Navbar";
import { BRAND, TAGLINE } from "@/components/site";
import { SiteFooter } from "@/components/SiteFooter";

export const metadata: Metadata = {
  title: { default: BRAND, template: `%s | ${BRAND}` },
  description: `${TAGLINE} Icebergs detected by Sentinel-1 radar, from Copernicus Marine data.`,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${googleSans.variable} ${googleSansCode.variable} ${bigShoulders.variable}`}>
      <body className="min-h-screen">
        <div className="flex min-h-screen flex-col">
          <Navbar />
          <main id="content" className="flex flex-1 flex-col">
            {children}
          </main>
          <SiteFooter />
        </div>
      </body>
    </html>
  );
}
