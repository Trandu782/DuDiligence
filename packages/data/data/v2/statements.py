"""Financial statement template registry and read-side service (V2).

This module is the single source of truth for the three Vietnamese financial
statements (Income Statement, Balance Sheet, Cash Flow) across Bank and Non-Bank
templates. The API publishes ``line_items`` directly from the registry so the UI
never hardcodes row lists or Vietnamese accounting labels.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session, sessionmaker

from data.db.base import session_scope
from data.v2.ratios import ratio_group_for
from data.v2.store import V2Store

StatementType = Literal["income_statement", "balance_sheet", "cash_flow"]
StatementPeriodType = Literal["annual", "quarter"]
StatementTemplateGroup = Literal["non_bank", "bank"]
StatementUnit = Literal["billion_vnd", "percent"]


class StatementLineItemSpec(BaseModel):
    """Metadata describing one line item in a financial statement template."""

    model_config = ConfigDict(frozen=True)

    key: str
    label_en: str
    label_vi: str
    section: str
    order: int
    is_subtotal: bool = False
    unit: StatementUnit = "billion_vnd"
    yoy_key: str | None = None
    qoq_key: str | None = None


def _spec(
    order: int,
    key: str,
    label_en: str,
    label_vi: str,
    section: str,
    *,
    is_subtotal: bool = False,
    unit: StatementUnit = "billion_vnd",
    yoy_key: str | None = None,
    qoq_key: str | None = None,
) -> StatementLineItemSpec:
    return StatementLineItemSpec(
        key=key,
        label_en=label_en,
        label_vi=label_vi,
        section=section,
        order=order,
        is_subtotal=is_subtotal,
        unit=unit,
        yoy_key=yoy_key,
        qoq_key=qoq_key,
    )


_NON_BANK_INCOME_STATEMENT: tuple[StatementLineItemSpec, ...] = (
    _spec(
        10,
        "revenue",
        "Net Revenue",
        "Doanh thu thuần",
        "Revenue & Gross Profit",
        yoy_key="yearRevenueGrowth",
        qoq_key="quarterRevenueGrowth",
    ),
    _spec(
        20,
        "costOfGoodSold",
        "Cost of Goods Sold",
        "Giá vốn hàng bán",
        "Revenue & Gross Profit",
    ),
    _spec(
        30,
        "grossProfit",
        "Gross Profit",
        "Lợi nhuận gộp",
        "Revenue & Gross Profit",
        is_subtotal=True,
    ),
    _spec(
        40,
        "operationExpense",
        "Operating Expenses",
        "Chi phí hoạt động",
        "Operating Results",
    ),
    _spec(
        50,
        "operationProfit",
        "Operating Profit",
        "Lợi nhuận thuần từ HĐKD",
        "Operating Results",
        is_subtotal=True,
        yoy_key="yearOperationProfitGrowth",
        qoq_key="quarterOperationProfitGrowth",
    ),
    _spec(
        60,
        "interestExpense",
        "Interest Expense",
        "Chi phí lãi vay",
        "Operating Results",
    ),
    _spec(
        70,
        "preTaxProfit",
        "Profit Before Tax",
        "Lợi nhuận trước thuế",
        "Net Income",
        is_subtotal=True,
    ),
    _spec(
        80,
        "postTaxProfit",
        "Profit After Tax",
        "Lợi nhuận sau thuế",
        "Net Income",
        is_subtotal=True,
    ),
    _spec(
        90,
        "shareHolderIncome",
        "Net Income Attributable to Shareholders",
        "LNST cổ đông công ty mẹ",
        "Net Income",
        is_subtotal=True,
        yoy_key="yearShareHolderIncomeGrowth",
        qoq_key="quarterShareHolderIncomeGrowth",
    ),
    _spec(
        100,
        "ebitda",
        "EBITDA",
        "EBITDA",
        "Supplemental",
    ),
)

_BANK_INCOME_STATEMENT: tuple[StatementLineItemSpec, ...] = (
    _spec(
        10,
        "netInterestIncome",
        "Net Interest Income",
        "Thu nhập lãi thuần",
        "Operating Income",
        yoy_key="yearNetInterestIncomeGrowth",
        qoq_key="quarterNetInterestIncomeGrowth",
    ),
    _spec(
        20,
        "serviceProfit",
        "Net Fee & Commission Income",
        "Lãi thuần từ hoạt động dịch vụ",
        "Operating Income",
    ),
    _spec(
        30,
        "investProfit",
        "Investment & Trading Income",
        "Lãi thuần từ chứng khoán & đầu tư",
        "Operating Income",
    ),
    _spec(
        40,
        "otherProfit",
        "Other Operating Income",
        "Lãi thuần từ hoạt động khác",
        "Operating Income",
    ),
    _spec(
        50,
        "totalOperationIncome",
        "Total Operating Income",
        "Tổng thu nhập hoạt động",
        "Operating Income",
        is_subtotal=True,
        yoy_key="yearTotalOperationIncomeGrowth",
        qoq_key="quarterTotalOperationIncomeGrowth",
    ),
    _spec(
        60,
        "operationExpense",
        "Operating Expenses",
        "Chi phí hoạt động",
        "Expenses & Provisions",
    ),
    _spec(
        70,
        "preProvisionOperatingProfit",
        "Pre-Provision Operating Profit",
        "LN thuần trước dự phòng RRTD",
        "Expenses & Provisions",
        is_subtotal=True,
    ),
    _spec(
        80,
        "provisionExpense",
        "Credit Provision Expense",
        "Chi phí dự phòng rủi ro tín dụng",
        "Expenses & Provisions",
    ),
    _spec(
        90,
        "preTaxProfit",
        "Profit Before Tax",
        "Tổng lợi nhuận trước thuế",
        "Net Income",
        is_subtotal=True,
    ),
    _spec(
        100,
        "postTaxProfit",
        "Profit After Tax",
        "Lợi nhuận sau thuế",
        "Net Income",
        is_subtotal=True,
    ),
    _spec(
        110,
        "shareHolderIncome",
        "Net Income Attributable to Shareholders",
        "LNST cổ đông ngân hàng",
        "Net Income",
        is_subtotal=True,
        yoy_key="yearShareHolderIncomeGrowth",
        qoq_key="quarterShareHolderIncomeGrowth",
    ),
)

_NON_BANK_BALANCE_SHEET: tuple[StatementLineItemSpec, ...] = (
    # Assets
    _spec(10, "shortAsset", "Current Assets", "Tài sản ngắn hạn", "Assets", is_subtotal=True),
    _spec(20, "cash", "Cash & Cash Equivalents", "Tiền và tương đương tiền", "Assets"),
    _spec(30, "shortInvest", "Short-Term Investments", "Đầu tư tài chính ngắn hạn", "Assets"),
    _spec(40, "shortReceivable", "Short-Term Receivables", "Các khoản phải thu ngắn hạn", "Assets"),
    _spec(50, "inventory", "Inventory", "Hàng tồn kho", "Assets"),
    _spec(60, "longAsset", "Non-Current Assets", "Tài sản dài hạn", "Assets", is_subtotal=True),
    _spec(70, "fixedAsset", "Fixed Assets", "Tài sản cố định", "Assets"),
    _spec(80, "otherAsset", "Other Assets", "Tài sản khác", "Assets"),
    _spec(90, "totalAsset", "Total Assets", "Tổng cộng tài sản", "Assets", is_subtotal=True),
    # Liabilities
    _spec(100, "shortDebt", "Short-Term Debt", "Nợ vay ngắn hạn", "Liabilities"),
    _spec(110, "longDebt", "Long-Term Debt", "Nợ vay dài hạn", "Liabilities"),
    _spec(120, "payable", "Payables & Liabilities", "Nợ phải trả", "Liabilities"),
    _spec(
        130,
        "totalLiabilities",
        "Total Liabilities",
        "Tổng nợ phải trả",
        "Liabilities",
        is_subtotal=True,
    ),
    # Equity
    _spec(140, "totalCapital", "Charter / Contributed Capital", "Vốn góp của chủ sở hữu", "Equity"),
    _spec(
        150,
        "unDistributedIncome",
        "Retained Earnings",
        "Lợi nhuận sau thuế chưa phân phối",
        "Equity",
    ),
    _spec(
        160,
        "minorShareHolderProfit",
        "Non-Controlling Interest",
        "Lợi ích cổ đông không kiểm soát",
        "Equity",
    ),
    _spec(
        170,
        "totalEquity",
        "Total Shareholders' Equity",
        "Vốn chủ sở hữu",
        "Equity",
        is_subtotal=True,
    ),
)

_BANK_BALANCE_SHEET: tuple[StatementLineItemSpec, ...] = (
    # Assets
    _spec(10, "cash", "Cash & Precious Metals", "Tiền mặt, vàng bạc", "Assets"),
    _spec(20, "centralBankDeposit", "Deposits at Central Bank", "Tiền gửi tại NHNN", "Assets"),
    _spec(
        30,
        "otherBankDeposit",
        "Interbank Deposits",
        "Tiền gửi tại các TCTD khác",
        "Assets",
    ),
    _spec(40, "otherBankLoan", "Interbank Loans", "Cho vay các TCTD khác", "Assets"),
    _spec(50, "investmentSecurities", "Investment Securities", "Chứng khoán đầu tư", "Assets"),
    _spec(60, "customerLoan", "Gross Customer Loans", "Cho vay khách hàng", "Assets"),
    _spec(70, "provision", "Loan Loss Provisions", "Dự phòng rủi ro cho vay KH", "Assets"),
    _spec(
        80,
        "netCustomerLoan",
        "Net Customer Loans",
        "Cho vay khách hàng ròng",
        "Assets",
        is_subtotal=True,
    ),
    _spec(90, "fixedAsset", "Fixed Assets", "Tài sản cố định", "Assets"),
    _spec(
        100,
        "receivableInterest",
        "Accrued Interest Receivables",
        "Lãi và phí phải thu",
        "Assets",
    ),
    _spec(110, "otherAsset", "Other Assets", "Tài sản có khác", "Assets"),
    _spec(120, "totalAsset", "Total Assets", "Tổng tài sản", "Assets", is_subtotal=True),
    _spec(130, "nonPerformingLoan", "Non-Performing Loans", "Nợ xấu", "Assets"),
    # Liabilities
    _spec(
        140,
        "oweCentralBank",
        "Borrowings from Central Bank",
        "Các khoản nợ Chính phủ & NHNN",
        "Liabilities",
    ),
    _spec(
        150,
        "oweOtherBank",
        "Interbank Deposits & Borrowings",
        "Tiền gửi và vay các TCTD khác",
        "Liabilities",
    ),
    _spec(160, "otherBankCredit", "Other Interbank Credit", "Vay TCTD khác", "Liabilities"),
    _spec(170, "deposit", "Customer Deposits", "Tiền gửi của khách hàng", "Liabilities"),
    _spec(
        180,
        "valuablePaper",
        "Valuable Papers Issued",
        "Phát hành giấy tờ có giá",
        "Liabilities",
    ),
    _spec(
        190,
        "payableInterest",
        "Accrued Interest Payables",
        "Lãi và phí phải trả",
        "Liabilities",
    ),
    _spec(200, "otherDebt", "Other Liabilities", "Các khoản nợ khác", "Liabilities"),
    _spec(
        210,
        "totalDebt",
        "Total Liabilities",
        "Tổng nợ phải trả",
        "Liabilities",
        is_subtotal=True,
    ),
    # Equity
    _spec(220, "charterCapital", "Charter Capital", "Vốn điều lệ", "Equity"),
    _spec(230, "fund", "Reserves & Funds", "Quỹ của TCTD", "Equity"),
    _spec(240, "unDistributedIncome", "Retained Earnings", "Lợi nhuận chưa phân phối", "Equity"),
    _spec(
        250,
        "minorShareHolderProfit",
        "Non-Controlling Interest",
        "Lợi ích cổ đông thiểu số",
        "Equity",
    ),
    _spec(260, "totalEquity", "Total Equity", "Vốn chủ sở hữu", "Equity", is_subtotal=True),
)

_CASH_FLOW_STATEMENT: tuple[StatementLineItemSpec, ...] = (
    _spec(
        10,
        "fromSale",
        "Operating Cash Flow",
        "Lưu chuyển tiền thuần từ HĐKD",
        "Operating Cash Flow",
        is_subtotal=True,
    ),
    _spec(
        20,
        "investCost",
        "Capital Expenditures",
        "Mua sắm TSCĐ & đầu tư",
        "Investing Cash Flow",
    ),
    _spec(
        30,
        "fromInvest",
        "Investing Cash Flow",
        "Lưu chuyển tiền thuần từ HĐĐT",
        "Investing Cash Flow",
        is_subtotal=True,
    ),
    _spec(
        40,
        "fromFinancial",
        "Financing Cash Flow",
        "Lưu chuyển tiền thuần từ HĐTC",
        "Financing Cash Flow",
        is_subtotal=True,
    ),
    _spec(
        50,
        "freeCashFlow",
        "Free Cash Flow",
        "Dòng tiền tự do",
        "Free Cash Flow",
        is_subtotal=True,
    ),
)

#: Single-source-of-truth registry of financial statement line items.
STATEMENT_TEMPLATES: dict[
    tuple[StatementTemplateGroup, StatementType], tuple[StatementLineItemSpec, ...]
] = {
    ("non_bank", "income_statement"): _NON_BANK_INCOME_STATEMENT,
    ("bank", "income_statement"): _BANK_INCOME_STATEMENT,
    ("non_bank", "balance_sheet"): _NON_BANK_BALANCE_SHEET,
    ("bank", "balance_sheet"): _BANK_BALANCE_SHEET,
    ("non_bank", "cash_flow"): _CASH_FLOW_STATEMENT,
    ("bank", "cash_flow"): _CASH_FLOW_STATEMENT,
}


def template_group_for(sector_name: str | None) -> StatementTemplateGroup:
    """Map an ICB level-2 sector name to ``bank`` or ``non_bank``."""
    return "bank" if ratio_group_for(sector_name) == "banks" else "non_bank"


def get_statement_template(
    template_group: StatementTemplateGroup, statement_type: StatementType
) -> list[StatementLineItemSpec]:
    """Return the ordered line-item specification list for a statement template."""
    return list(STATEMENT_TEMPLATES[(template_group, statement_type)])


def format_statement_period_label(
    period: date, period_type: StatementPeriodType
) -> str:
    """Format a reporting period as ``2025`` (annual) or ``Q3/25`` (quarter)."""
    if period_type == "annual":
        return str(period.year)
    quarter = (period.month - 1) // 3 + 1
    return f"Q{quarter}/{str(period.year)[-2:]}"


class StatementPeriodColumn(BaseModel):
    """One reporting period column ordered oldest -> newest in the statement table."""

    model_config = ConfigDict(frozen=True)

    period: date
    label: str
    values: dict[str, float | None] = Field(default_factory=dict)
    yoy: dict[str, float | None] = Field(default_factory=dict)
    qoq: dict[str, float | None] = Field(default_factory=dict)


class FinancialStatementsResponse(BaseModel):
    """Typed financial statement payload served by ``GET /v2/fundamentals/{symbol}/statements``."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    company_name: str | None = None
    sector: str | None = None
    template_group: StatementTemplateGroup
    statement_type: StatementType
    period_type: StatementPeriodType
    unit: Literal["billion_vnd"] = "billion_vnd"
    provider: str | None = None
    data_as_of: date | None = None
    available_period_types: list[StatementPeriodType] = Field(default_factory=list)
    line_items: list[StatementLineItemSpec] = Field(default_factory=list)
    periods: list[StatementPeriodColumn] = Field(default_factory=list)


class FinancialStatementsService:
    """Serve stored financial statements with backend-published line-item specs."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get_statements(
        self,
        symbol: str,
        *,
        statement_type: StatementType = "income_statement",
        period_type: StatementPeriodType = "annual",
        limit: int = 8,
    ) -> FinancialStatementsResponse:
        """Load up to ``limit`` periods (ordered oldest -> newest) for ``symbol``."""
        code = symbol.strip().upper()
        with session_scope(self._session_factory) as session:
            store = V2Store(session)
            if not store.has_any_statements(code):
                raise LookupError(f"no financial statements stored for {code}")
            sector_record = store.get_sector(code)
            sector = sector_record.icb_level2_name if sector_record else None
            master_record = store.get_ticker_master(code)
            raw_name = master_record.name if master_record else None
            company_name = raw_name.strip() or None if raw_name else None
            rows = store.get_statements(
                code,
                statement_type=statement_type,
                period_type=period_type,
                limit=limit,
            )
            raw_period_types = store.list_statement_period_types(
                code, statement_type=statement_type
            )
            if not raw_period_types:
                raw_period_types = store.list_statement_period_types(code)

        # Prefer the stored template_group if rows exist; otherwise infer from sector.
        template_group = (
            rows[0].template_group
            if rows
            else template_group_for(sector)
        )
        specs = get_statement_template(template_group, statement_type)

        # Order periods oldest -> newest (newest on the right).
        ordered_rows = list(reversed(rows))
        columns: list[StatementPeriodColumn] = []
        for record in ordered_rows:
            values: dict[str, float | None] = {}
            yoy: dict[str, float | None] = {}
            qoq: dict[str, float | None] = {}
            for spec in specs:
                values[spec.key] = record.items.get(spec.key)
                if spec.yoy_key:
                    yoy[spec.key] = record.items.get(spec.yoy_key)
                if spec.qoq_key:
                    qoq[spec.key] = record.items.get(spec.qoq_key)
            columns.append(
                StatementPeriodColumn(
                    period=record.period,
                    label=format_statement_period_label(record.period, period_type),
                    values=values,
                    yoy=yoy,
                    qoq=qoq,
                )
            )

        ordered_types: list[StatementPeriodType] = [
            pt for pt in ("annual", "quarter") if pt in raw_period_types
        ]
        provider = rows[0].source if rows else None
        data_as_of = max((r.data_as_of for r in rows), default=None)

        return FinancialStatementsResponse(
            symbol=code,
            company_name=company_name,
            sector=sector,
            template_group=template_group,
            statement_type=statement_type,
            period_type=period_type,
            unit="billion_vnd",
            provider=provider,
            data_as_of=data_as_of,
            available_period_types=ordered_types,
            line_items=specs,
            periods=columns,
        )


__all__ = [
    "STATEMENT_TEMPLATES",
    "FinancialStatementsResponse",
    "FinancialStatementsService",
    "StatementLineItemSpec",
    "StatementPeriodColumn",
    "StatementPeriodType",
    "StatementTemplateGroup",
    "StatementType",
    "StatementUnit",
    "format_statement_period_label",
    "get_statement_template",
    "template_group_for",
]
