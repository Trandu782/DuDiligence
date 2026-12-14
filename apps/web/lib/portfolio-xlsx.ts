/**
 * Lazy-loaded Excel (.xlsx) trading-history template generator and workbook parser.
 *
 * `exceljs` is loaded via dynamic `import("exceljs")` inside each async entry point
 * so it stays out of the initial client bundle.
 */

import type ExcelJS from "exceljs";

import { parseHoldingsCsv, type CsvHolding } from "./portfolio-csv";
import {
  MOCK_TRADE_ROWS,
  TRADE_CSV_COLUMNS,
  aggregateTradesToHoldings,
  detectTabularFormat,
  parseTradeLogRows,
  type TabularImportResult,
} from "./trade-log";

const XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const CLEAN_COMMA_INT_RE = /^\d{1,3}(?:,\d{3})+$/;

async function loadExcelWorkbookCtor(): Promise<typeof ExcelJS.Workbook> {
  const mod = (await import("exceljs")) as typeof ExcelJS & {
    default?: typeof ExcelJS;
  };
  return mod.Workbook ?? mod.default?.Workbook ?? mod.Workbook;
}

function cellToString(value: unknown): string {
  if (value === null || value === undefined) {
    return "";
  }
  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? "" : value.toISOString().slice(0, 10);
  }
  if (typeof value === "object") {
    const record = value as Record<string, unknown>;
    if ("result" in record) {
      return cellToString(record.result);
    }
    if ("richText" in record && Array.isArray(record.richText)) {
      return record.richText
        .map((part) => {
          if (typeof part === "object" && part !== null && "text" in part) {
            return String((part as { text?: unknown }).text ?? "");
          }
          return "";
        })
        .join("")
        .trim();
    }
    if ("text" in record && typeof record.text === "string") {
      return record.text.trim();
    }
    if ("error" in record) {
      return "";
    }
    return "";
  }
  if (typeof value === "number") {
    return Number.isFinite(value) ? String(value) : "";
  }
  if (typeof value === "boolean") {
    return value ? "TRUE" : "FALSE";
  }
  if (typeof value === "string") {
    return value.trim();
  }
  return "";
}

function normalizeHoldingsNumericCell(value: string): string {
  const trimmed = value.trim();
  return CLEAN_COMMA_INT_RE.test(trimmed) ? trimmed.replace(/,/g, "") : trimmed;
}

function holdingsRowsToCsv(rows: readonly (readonly string[])[]): string | null {
  const header = rows[0] ?? [];
  const normalized = header.map((h) => h.trim().toLowerCase());
  const symbolCol = normalized.indexOf("symbol");
  const sharesCol = normalized.indexOf("shares");
  const avgCostCol = normalized.indexOf("avg_cost");
  const buyDateCol = normalized.indexOf("buy_date");
  if (symbolCol === -1 || sharesCol === -1 || avgCostCol === -1) {
    return null;
  }

  const lines = ["symbol,shares,avg_cost,buy_date"];
  for (let i = 1; i < rows.length; i += 1) {
    const row = rows[i]!;
    const symbol = (row[symbolCol] ?? "").trim();
    const shares = normalizeHoldingsNumericCell(row[sharesCol] ?? "");
    const avgCost = normalizeHoldingsNumericCell(row[avgCostCol] ?? "");
    const buyDate = buyDateCol >= 0 ? (row[buyDateCol] ?? "").trim() : "";
    lines.push(`${symbol},${shares},${avgCost},${buyDate}`);
  }
  return lines.join("\n");
}

/**
 * Build a two-sheet `.xlsx` trading-history template workbook in memory.
 */
export async function buildTradeTemplateWorkbookBytes(): Promise<Uint8Array> {
  const WorkbookCtor = await loadExcelWorkbookCtor();
  const workbook = new WorkbookCtor();
  workbook.creator = "DuDiligence";
  workbook.created = new Date();

  const tradesSheet = workbook.addWorksheet("Trades", {
    views: [{ state: "frozen", ySplit: 1 }],
  });

  tradesSheet.columns = [
    { header: TRADE_CSV_COLUMNS[0], key: "date", width: 14 },
    { header: TRADE_CSV_COLUMNS[1], key: "symbol", width: 12 },
    { header: TRADE_CSV_COLUMNS[2], key: "side", width: 10 },
    { header: TRADE_CSV_COLUMNS[3], key: "shares", width: 12 },
    { header: TRADE_CSV_COLUMNS[4], key: "price", width: 14 },
    { header: TRADE_CSV_COLUMNS[5], key: "fee", width: 12 },
    { header: TRADE_CSV_COLUMNS[6], key: "note", width: 24 },
  ];

  const headerRow = tradesSheet.getRow(1);
  headerRow.font = { bold: true };
  headerRow.commit();

  tradesSheet.getColumn(1).numFmt = "@";
  tradesSheet.getColumn(4).numFmt = "#,##0";
  tradesSheet.getColumn(5).numFmt = "#,##0";
  tradesSheet.getColumn(6).numFmt = "#,##0";

  for (const row of MOCK_TRADE_ROWS) {
    tradesSheet.addRow({
      date: row.date,
      symbol: row.symbol,
      side: row.side,
      shares: row.shares,
      price: row.price,
      fee: row.fee ?? 0,
      note: row.note ?? "",
    });
  }

  for (let rowNumber = 2; rowNumber <= 500; rowNumber += 1) {
    tradesSheet.getCell(`C${rowNumber}`).dataValidation = {
      type: "list",
      allowBlank: false,
      formulae: ['"BUY,SELL"'],
    };
  }

  const guideSheet = workbook.addWorksheet("Instructions");
  guideSheet.columns = [
    { header: "Field", key: "field", width: 16 },
    { header: "Requirement", key: "requirement", width: 14 },
    { header: "Details", key: "details", width: 68 },
  ];
  guideSheet.getRow(1).font = { bold: true };
  guideSheet.addRows([
    {
      field: "date",
      requirement: "Required",
      details: "Trade execution date in ISO format YYYY-MM-DD (e.g. 2024-03-15).",
    },
    {
      field: "symbol",
      requirement: "Required",
      details: "HOSE / HNX / UPCOM ticker code (e.g. VNM, FPT, ACB).",
    },
    {
      field: "side",
      requirement: "Required",
      details: "BUY or SELL. Same-day BUY rows are applied before SELL rows.",
    },
    {
      field: "shares",
      requirement: "Required",
      details: "Positive whole number of shares traded.",
    },
    {
      field: "price",
      requirement: "Required",
      details: "Execution price in whole VND per share (e.g. 67500).",
    },
    {
      field: "fee",
      requirement: "Optional",
      details: "Brokerage fee & tax in whole VND (defaults to 0; added to BUY cost basis).",
    },
    {
      field: "note",
      requirement: "Optional",
      details: "Free-text memo ignored during portfolio aggregation.",
    },
    {
      field: "Aggregation",
      requirement: "Behavior",
      details:
        "Trades are sorted chronologically using moving-average cost basis. Symbols with 0 net open shares are omitted on import.",
    },
  ]);

  const buffer = await workbook.xlsx.writeBuffer();
  return new Uint8Array(buffer);
}

/**
 * Trigger a browser download of the `.xlsx` trading-history template.
 */
export async function downloadTradeTemplateXlsx(
  filename = "trading-history-template.xlsx",
): Promise<void> {
  const bytes = await buildTradeTemplateWorkbookBytes();
  const copy = new Uint8Array(bytes.byteLength);
  copy.set(bytes);
  const blob = new Blob([copy.buffer], { type: XLSX_MIME });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

/**
 * Parse an uploaded `.xlsx` ArrayBuffer, auto-detecting trade-log vs holdings sheets.
 */
export async function parsePortfolioXlsx(buffer: ArrayBuffer): Promise<TabularImportResult> {
  const emptyError = (message: string): TabularImportResult => ({
    format: "trade_log",
    holdings: [] as CsvHolding[],
    tradeCount: 0,
    closedSymbols: [],
    errors: [message],
  });

  let workbook: ExcelJS.Workbook;
  try {
    const WorkbookCtor = await loadExcelWorkbookCtor();
    workbook = new WorkbookCtor();
    await workbook.xlsx.load(buffer);
  } catch (err: unknown) {
    return emptyError(
      `Could not read XLSX file: ${err instanceof Error ? err.message : "invalid workbook"}`,
    );
  }

  const sheet =
    workbook.worksheets.find((ws) => ws.name.trim().toLowerCase() === "trades") ??
    workbook.worksheets[0];

  if (!sheet) {
    return emptyError("Workbook contains no worksheets.");
  }

  const rows: string[][] = [];
  sheet.eachRow({ includeEmpty: false }, (row) => {
    const colCount = Math.max(sheet.columnCount || 0, row.cellCount || 0);
    const cells: string[] = [];
    for (let col = 1; col <= colCount; col += 1) {
      cells.push(cellToString(row.getCell(col).value));
    }
    if (cells.some((cell) => cell !== "")) {
      rows.push(cells);
    }
  });

  if (rows.length === 0) {
    return emptyError("Workbook sheet is empty.");
  }

  const format = detectTabularFormat(rows[0] ?? []);
  if (format === "trade_log") {
    const parsed = parseTradeLogRows(rows);
    if (parsed.errors.length > 0) {
      return {
        format: "trade_log",
        holdings: [],
        tradeCount: 0,
        closedSymbols: [],
        errors: parsed.errors,
      };
    }
    return {
      format: "trade_log",
      ...aggregateTradesToHoldings(parsed.trades),
    };
  }

  if (format === "holdings") {
    const csvText = holdingsRowsToCsv(rows);
    if (csvText === null) {
      return emptyError("Unrecognized holdings header row.");
    }
    const parsed = parseHoldingsCsv(csvText);
    return {
      format: "holdings",
      holdings: parsed.holdings,
      tradeCount: 0,
      closedSymbols: [],
      errors: parsed.errors,
    };
  }

  return emptyError(
    "Unrecognized header row. Expected trade log columns (date, symbol, side, shares, price) or holdings columns (symbol, shares, avg_cost, buy_date).",
  );
}
