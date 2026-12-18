import type { Metadata } from "next";
import "maplibre-gl/dist/maplibre-gl.css";
import "./globals.css";
import Kopfzeile from "@/components/Kopfzeile";

export const metadata: Metadata = {
  title: "Grundriss · Grundstücks-Steckbrief",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="de">
      <body>
        <Kopfzeile />
        {children}
      </body>
    </html>
  );
}
