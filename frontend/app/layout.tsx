import "./globals.css";

export const metadata = {
  title: "Lenny Growth Assistant",
  description:
    "Grounded conversational assistant over Lenny's Podcast transcripts.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-white text-neutral-900 antialiased">{children}</body>
    </html>
  );
}
