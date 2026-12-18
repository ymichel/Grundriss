import type { Metadata } from "next";
import "maplibre-gl/dist/maplibre-gl.css";
import "./globals.css";
import UpdateHinweis from "@/components/UpdateHinweis";

export const metadata: Metadata = {
  title: "Grundriss · Grundstücks-Steckbrief",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="de">
      <body>
        {children}
        <UpdateHinweis />
      </body>
    </html>
  );
}
