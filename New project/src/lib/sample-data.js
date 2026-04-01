export const sampleInvoice = {
  invoice_number: "INV-1001",
  supplier_name: "Acme Supplies",
  invoice_date: "2026-03-18",
  line_items: [
    {
      sku: "SKU-001",
      description: "Industrial bolts",
      quantity: 10,
      unit_price: 5.5,
      total_price: 55
    },
    {
      sku: "SKU-002",
      description: "Safety gloves",
      quantity: 4,
      unit_price: 12.5,
      total_price: 50
    }
  ],
  subtotal: 105,
  tax: 8.4,
  total: 113.4
};

export const samplePurchaseOrder = {
  po_number: "PO-1001",
  supplier_name: "Acme Supplies",
  line_items: [
    {
      sku: "SKU-001",
      description: "Industrial bolts",
      quantity: 10,
      unit_price: 5.5,
      total_price: 55
    },
    {
      sku: "SKU-002",
      description: "Safety gloves",
      quantity: 4,
      unit_price: 12.5,
      total_price: 50
    }
  ]
};

export const sampleExistingInvoices = ["INV-0999"];

