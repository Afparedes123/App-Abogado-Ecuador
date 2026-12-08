import type { Metadata } from "next";
import { AppAccessPinModal } from "@/components/AppAccessPinModal";
import "./globals.css";

export const metadata: Metadata = {
  title: "App Abogado Ecuador | Motor Jurídico e IA",
  description:
    "Plataforma de diagnóstico, investigación normativa y jurisprudencia ecuatoriana (CCE/CNJ) en tiempo real.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="es">
      <body className="min-h-screen antialiased">
        {children}
        <AppAccessPinModal />
      </body>
    </html>
  );
}
