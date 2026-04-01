import "./globals.css";

export const metadata = {
  title: "Invoice PO Verifier",
  description: "Verify supplier invoices against purchase orders."
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

