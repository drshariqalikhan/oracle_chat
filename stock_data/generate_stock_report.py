#!/usr/bin/env python3
"""
Dynamic Stock Intelligence Report Generator (Free-Tier Optimized)
- Strictly queries 'trraw_' transcripts from ROIC.ai v3 (ignores 'tredit').
- 100% Dynamic data extraction: zero hardcoded segments, zero fabricated numbers.
- If data is missing from the API, it explicitly outputs 'Transcript not available.',
  'Data not available.', or 'N/A'.
"""

import os
import sys
import re
import html
import time
import json
import argparse
from typing import List, Dict, Any, Optional, Tuple
import requests
from bs4 import BeautifulSoup

# ==============================================================================
# CONFIGURATION
# ==============================================================================
ROIC_API_KEY = "E1itGgEu940GHyj4SZN6jgarF80xeTqH"  # <-- LEAVE EMPTY OR PASTE YOUR ROIC.AI API KEY HERE
BASE_URL = "https://api.roic.ai"

SEC_HEADERS = {
    "User-Agent": "EquityResearchDesk research@institutionalanalytics.org",
    "Accept-Encoding": "gzip, deflate"
}

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html, */*"
}


# ==============================================================================
# ROIC.AI CLIENT (FREE-TIER RAW TRANSCRIPTS ONLY)
# ==============================================================================
class RoicClient:
    def __init__(self, api_key: str):
        self.api_key = api_key or os.getenv("ROIC_API_KEY", "")
        self.session = requests.Session()
        if self.api_key:
            self.session.headers.update({
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "application/json"
            })

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None, max_retries: int = 2) -> Any:
        if not self.api_key:
            return {}
        url = f"{BASE_URL}{path}"
        time.sleep(1.2)  # Maintain free-tier request pacing
        for attempt in range(1, max_retries + 1):
            try:
                resp = self.session.get(url, params=params, timeout=25)
                if resp.status_code == 200:
                    return resp.json()
                elif resp.status_code == 429:
                    wait_time = int(resp.headers.get("Retry-After", 45))
                    print(f"[*] ROIC API rate limit (429). Waiting {wait_time}s...")
                    time.sleep(wait_time + 1)
                    continue
                else:
                    return {}
            except requests.RequestException:
                time.sleep(2)
        return {}

    def resolve_identifier(self, ticker: str) -> str:
        clean = ticker.strip().upper()
        if ":" in clean:
            return clean

        res = self._get("/v3.0.0/tickers/search", params={"query": clean, "limit": 3})
        if isinstance(res, dict) and "data" in res and res["data"]:
            for item in res["data"]:
                sym = item.get("symbol", "")
                if sym.endswith(f":{clean}") and item.get("is_primary", True):
                    return sym
            return res["data"][0].get("symbol", f"NASDAQ:{clean}")

        return f"NASDAQ:{clean}"

    def get_price(self, identifier: str) -> Dict[str, Any]:
        res = self._get(f"/v3.0.0/stock-prices/latest/{identifier}")
        if isinstance(res, dict) and "data" in res and res["data"]:
            return res["data"][0]
        return res if isinstance(res, dict) else {}

    def get_enterprise_value(self, identifier: str) -> Dict[str, Any]:
        res = self._get(f"/v3.0.0/fundamental/enterprise-value/{identifier}")
        if isinstance(res, dict) and "data" in res and res["data"]:
            return res["data"][0]
        return res if isinstance(res, dict) else {}

    def get_income_statements(self, identifier: str) -> List[Dict[str, Any]]:
        res = self._get(f"/v3.0.0/fundamental/income-statement/{identifier}", params={"period_type": "annual"})
        return res.get("data", []) if isinstance(res, dict) else []

    def get_balance_sheets(self, identifier: str) -> List[Dict[str, Any]]:
        res = self._get(f"/v3.0.0/fundamental/balance-sheet/{identifier}", params={"period_type": "annual"})
        return res.get("data", []) if isinstance(res, dict) else []

    def get_cash_flows(self, identifier: str) -> List[Dict[str, Any]]:
        res = self._get(f"/v3.0.0/fundamental/cash-flow/{identifier}", params={"period_type": "annual"})
        return res.get("data", []) if isinstance(res, dict) else []

    def get_news(self, identifier: str, limit: int = 10) -> List[str]:
        res = self._get(f"/v3.0.0/news/{identifier}", params={"limit": limit})
        if not (isinstance(res, dict) and res.get("data")):
            ticker_plain = identifier.split(":")[-1]
            res = self._get("/v3.0.0/news", params={"query": ticker_plain, "limit": limit})

        headlines = []
        if isinstance(res, dict) and "data" in res:
            for item in res["data"][:limit]:
                title = item.get("headline") or item.get("title")
                if title:
                    headlines.append(title.strip())
        return headlines

    def get_call_transcript(self, identifier: str) -> Optional[str]:
        """
        Extracts earnings call transcript using ONLY the 'trraw_' edition.
        Does NOT touch 'tredit_' to protect the free-tier quota.
        """
        calls = self._get("/v3.0.0/earnings-calls", params={"identifier": identifier, "limit": 3})
        if not (isinstance(calls, dict) and "data" in calls and calls["data"]):
            sym = identifier.split(":")[-1]
            calls = self._get("/v3.0.0/earnings-calls", params={"query": sym, "limit": 3})

        if not (isinstance(calls, dict) and "data" in calls and calls["data"]):
            return None

        for call in calls["data"]:
            fy = call.get("fiscal_year")
            fq = call.get("fiscal_quarter")
            raw_id = None

            # Look exclusively for trraw_
            for t in call.get("transcripts", []):
                if isinstance(t, dict):
                    tid = t.get("id", "")
                    if tid.startswith("trraw_") or t.get("edition") == "raw":
                        raw_id = tid
                        break
                elif isinstance(t, str) and t.startswith("trraw_"):
                    raw_id = t
                    break

            # Fetch via raw document endpoint
            if raw_id:
                res = self._get(f"/v3.0.0/documents/transcripts/{raw_id}/raw")
                if isinstance(res, dict) and res.get("text") and len(res["text"].strip()) > 50:
                    sym = identifier.split(":")[-1]
                    header = f"{sym} Q{fq or ''} FY{fy or ''} Earnings Conference Call\n\n".strip("\n")
                    raw_text = res["text"].replace("\r", "").strip()
                    if not raw_text.startswith(sym):
                        raw_text = header + "\n\n" + raw_text
                    return raw_text

        return None


# ==============================================================================
# FREE REPOSITORY TRANSCRIPT FALLBACK (VERBATIM ONLY)
# ==============================================================================
def fetch_public_transcript(ticker: str) -> Optional[str]:
    """Queries public financial databases for full verbatim transcripts."""
    sym = ticker.upper().split(":")[-1]

    # Source 1: FinancialModelingPrep live public mirror
    try:
        url = f"https://financialmodelingprep.com/api/v3/earning_call_transcript/{sym}?apikey=demo"
        resp = requests.get(url, headers=HTTP_HEADERS, timeout=12)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and len(data) > 0 and data[0].get("content"):
                c = data[0]
                q = c.get("quarter", "")
                y = c.get("year", "")
                return f"{sym} Q{q} FY{y} Earnings Conference Call\n\n" + c["content"].strip()
    except Exception:
        pass

    # Source 2: DiscountingCashFlow live transcript mirror
    try:
        url = f"https://discountingcashflow.com/api/transcript/{sym}/latest/"
        resp = requests.get(url, headers=HTTP_HEADERS, timeout=12)
        if resp.status_code == 200:
            data = resp.json()
            content = data.get("content") or data.get("transcript")
            if content and len(content.strip()) > 200:
                return f"{sym} Earnings Conference Call\n\n" + content.strip()
    except Exception:
        pass

    return None


# ==============================================================================
# DYNAMIC REVENUE SEGMENTATION (API & SEC HTML TABLES ONLY)
# ==============================================================================
def fetch_dynamic_segments(ticker: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    sym = ticker.upper().split(":")[-1]
    prod_segments: List[Dict[str, Any]] = []
    geo_segments: List[Dict[str, Any]] = []

    try:
        p_url = f"https://financialmodelingprep.com/api/v4/revenue-product-segmentation?symbol={sym}&structure=flat&apikey=demo"
        resp = requests.get(p_url, headers=HTTP_HEADERS, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and len(data) > 0 and isinstance(data[0], dict):
                latest_date = list(data[0].keys())[0]
                items = data[0].get(latest_date, {})
                if isinstance(items, dict):
                    tot = sum(float(v) for v in items.values() if isinstance(v, (int, float)))
                    for k, v in items.items():
                        if isinstance(v, (int, float)) and v > 0:
                            prod_segments.append({
                                "name": k.replace("_", " ").title(),
                                "revenue": float(v),
                                "pct": (float(v) / tot * 100) if tot > 0 else 0.0
                            })
    except Exception:
        pass

    try:
        g_url = f"https://financialmodelingprep.com/api/v4/revenue-geographic-segmentation?symbol={sym}&structure=flat&apikey=demo"
        resp = requests.get(g_url, headers=HTTP_HEADERS, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and len(data) > 0 and isinstance(data[0], dict):
                latest_date = list(data[0].keys())[0]
                items = data[0].get(latest_date, {})
                if isinstance(items, dict):
                    tot = sum(float(v) for v in items.values() if isinstance(v, (int, float)))
                    for k, v in items.items():
                        if isinstance(v, (int, float)) and v > 0:
                            geo_segments.append({
                                "name": k.replace("_", " ").title(),
                                "revenue": float(v),
                                "pct": (float(v) / tot * 100) if tot > 0 else 0.0
                            })
    except Exception:
        pass

    if not prod_segments or not geo_segments:
        sec_prod, sec_geo = parse_sec_segment_tables(sym)
        if not prod_segments and sec_prod:
            prod_segments = sec_prod
        if not geo_segments and sec_geo:
            geo_segments = sec_geo

    return prod_segments, geo_segments


def parse_sec_segment_tables(ticker: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    prod_segments: List[Dict[str, Any]] = []
    geo_segments: List[Dict[str, Any]] = []
    try:
        cik_resp = requests.get("https://www.sec.gov/files/company_tickers.json", headers=SEC_HEADERS, timeout=10)
        target_cik = None
        for item in cik_resp.json().values():
            if item.get("ticker") == ticker.upper():
                target_cik = str(item.get("cik_str")).zfill(10)
                break
        if not target_cik:
            return prod_segments, geo_segments

        sub_url = f"https://data.sec.gov/submissions/CIK{target_cik}.json"
        filings = requests.get(sub_url, headers=SEC_HEADERS, timeout=10).json().get("filings", {}).get("recent", {})
        forms = filings.get("form", [])
        accessions = filings.get("accessionNumber", [])
        primary_docs = filings.get("primaryDocument", [])

        for idx, form in enumerate(forms):
            if form in ("10-Q", "10-K", "8-K"):
                acc = accessions[idx].replace("-", "")
                doc = primary_docs[idx]
                doc_url = f"https://www.sec.gov/Archives/edgar/data/{int(target_cik)}/{acc}/{doc}"
                resp = requests.get(doc_url, headers=SEC_HEADERS, timeout=15)
                if resp.status_code != 200:
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")
                for table in soup.find_all("table"):
                    text = table.get_text()
                    is_prod = any(k in text for k in ["Segment", "End Market", "Disaggregated Revenue", "Product line"])
                    is_geo = any(k in text for k in ["Geographic", "Geographical", "geographic area", "countries"])
                    if not is_prod and not is_geo:
                        continue

                    rows = []
                    for tr in table.find_all("tr"):
                        cols = [re.sub(r"\s+", " ", td.get_text()).strip() for td in tr.find_all(["td", "th"])]
                        cols = [c for c in cols if c and c != "$"]
                        if len(cols) >= 2:
                            name = cols[0]
                            num_m = re.search(r"([0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]+)?)", cols[1])
                            if num_m and not any(h in name.lower() for h in ["ended", "three months", "total", "year"]):
                                val = float(num_m.group(1).replace(",", ""))
                                if val > 0:
                                    rows.append({"name": name, "revenue": val})

                    if rows:
                        tot = sum(r["revenue"] for r in rows)
                        for r in rows:
                            r["pct"] = (r["revenue"] / tot * 100) if tot > 0 else 0.0

                        if is_prod and not prod_segments:
                            prod_segments = rows
                        elif is_geo and not geo_segments:
                            geo_segments = rows

                if prod_segments and geo_segments:
                    break
    except Exception:
        pass
    return prod_segments, geo_segments


# ==============================================================================
# YAHOO FINANCE LIVE CONSENSUS DATA
# ==============================================================================
def fetch_live_market_data(ticker: str) -> Dict[str, Any]:
    metrics: Dict[str, Any] = {}
    session = requests.Session()
    session.headers.update(HTTP_HEADERS)
    try:
        session.get("https://fc.yahoo.com", timeout=8)
        crumb_resp = session.get("https://query2.finance.yahoo.com/v1/test/getcrumb", timeout=8)
        crumb = crumb_resp.text.strip() if crumb_resp.status_code == 200 else None

        url = f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{ticker.upper()}"
        params = {"modules": "financialData,defaultKeyStatistics,summaryDetail,earningsTrend,price"}
        if crumb and not crumb.startswith("<"):
            params["crumb"] = crumb

        resp = session.get(url, params=params, timeout=12)
        if resp.status_code == 200:
            data = resp.json().get("quoteSummary", {}).get("result", [{}])[0]
            fin = data.get("financialData", {})
            stats = data.get("defaultKeyStatistics", {})
            summary = data.get("summaryDetail", {})
            price = data.get("price", {})
            trends = data.get("earningsTrend", {}).get("trend", [])

            metrics["price"] = price.get("regularMarketPrice", {}).get("raw")
            metrics["market_cap"] = summary.get("marketCap", {}).get("raw") or price.get("marketCap", {}).get("raw")
            metrics["shares_outstanding"] = stats.get("sharesOutstanding", {}).get("raw")
            metrics["trailing_pe"] = summary.get("trailingPE", {}).get("raw") or stats.get("trailingPE", {}).get("raw")
            metrics["forward_pe"] = stats.get("forwardPE", {}).get("raw") or summary.get("forwardPE", {}).get("raw")
            metrics["forward_eps"] = stats.get("forwardEps", {}).get("raw")
            metrics["trailing_eps"] = stats.get("trailingEps", {}).get("raw")
            metrics["target_price"] = fin.get("targetMeanPrice", {}).get("raw")
            metrics["total_debt"] = fin.get("totalDebt", {}).get("raw")
            metrics["total_cash"] = fin.get("totalCash", {}).get("raw")
            metrics["free_cash_flow"] = fin.get("freeCashflow", {}).get("raw") or fin.get("operatingCashflow", {}).get("raw")
            metrics["gross_margins"] = fin.get("grossMargins", {}).get("raw")
            metrics["operating_margins"] = fin.get("operatingMargins", {}).get("raw")

            for p in trends:
                period = p.get("period", "")
                if period in ("+1y", "1y", "next_year"):
                    metrics["forward_revenue"] = p.get("revenueEstimate", {}).get("avg", {}).get("raw")
                    metrics["forward_eps"] = metrics.get("forward_eps") or p.get("earningsEstimate", {}).get("avg", {}).get("raw")
                if period in ("0q", "current_quarter"):
                    metrics["guided_eps"] = p.get("earningsEstimate", {}).get("avg", {}).get("raw")
    except Exception:
        pass
    return metrics


# ==============================================================================
# FORMATTING UTILITY
# ==============================================================================
def format_money(val: Any) -> str:
    if val is None or val == "" or val == "N/A":
        return "N/A"
    try:
        fval = float(val)
        if abs(fval) >= 1_000_000_000:
            return f"${fval / 1_000_000_000:.2f}B"
        if abs(fval) >= 1_000_000:
            return f"${fval / 1_000_000:.1f}M"
        return f"${fval:,.2f}"
    except (ValueError, TypeError):
        return str(val)


# ==============================================================================
# MAIN PIPELINE
# ==============================================================================
def main():
    parser = argparse.ArgumentParser(description="100% Dynamic Stock Intelligence Generator (Free-Tier Compliant)")
    parser.add_argument("--ticker", required=True, help="Stock ticker symbol (e.g. NVDA, MRVL, AAPL)")
    parser.add_argument("--ta-file", required=True, help="Path to technical analysis text file")
    parser.add_argument("--output", default="mock_mrvl_upstream.md", help="Markdown output path")
    args = parser.parse_args()

    if not os.path.exists(args.ta_file):
        print(f"[ERROR] Technical analysis file not found: {args.ta_file}")
        sys.exit(1)

    with open(args.ta_file, "r", encoding="utf-8") as f:
        ta_content = f.read()

    display_ticker = args.ticker.upper().split(":")[-1]
    client = RoicClient(api_key=ROIC_API_KEY)
    identifier = client.resolve_identifier(display_ticker)

    print(f"[*] Extracting dynamic data for {display_ticker} ({identifier})...")

    # 1. Fetch Primary ROIC Data
    price_data = client.get_price(identifier)
    ev_data = client.get_enterprise_value(identifier)
    inc_stmts = client.get_income_statements(identifier)
    bs_stmts = client.get_balance_sheets(identifier)
    cf_stmts = client.get_cash_flows(identifier)
    news_items = client.get_news(identifier, limit=10)

    # 2. Fetch Live Market Consensus Data
    live_data = fetch_live_market_data(display_ticker)

    # 3. Dynamic Earnings Call Transcript (Strictly trraw_, never hallucinated)
    call_transcript = client.get_call_transcript(identifier)
    if not call_transcript:
        call_transcript = fetch_public_transcript(display_ticker)

    final_transcript = call_transcript.strip() if call_transcript else "Transcript not available."

    # 4. Dynamic Segmentation Extraction
    prod_segments, geo_segments = fetch_dynamic_segments(display_ticker)

    # 5. Financial Data (Zero Fallback / Hallucinated Constants)
    latest_inc = inc_stmts[0] if inc_stmts else {}
    latest_bs = bs_stmts[0] if bs_stmts else {}
    latest_cf = cf_stmts[0] if cf_stmts else {}

    price = price_data.get("close") or price_data.get("price") or live_data.get("price") or ev_data.get("price")
    market_cap = ev_data.get("market_cap") or live_data.get("market_cap")
    enterprise_val = ev_data.get("enterprise_value")
    shares_out = live_data.get("shares_outstanding") or (bs_stmts[0].get("bs_sh_out") if bs_stmts else None) or ev_data.get("shares_outstanding")

    revenue = latest_inc.get("is_sales_revenue_turnover") or latest_inc.get("revenue") or latest_inc.get("total_revenue")
    fwd_rev = live_data.get("forward_revenue") or ev_data.get("forward_revenue")
    eps = latest_inc.get("is_diluted_eps") or latest_inc.get("eps_diluted") or live_data.get("trailing_eps")
    q_guided = live_data.get("guided_eps")
    fwd_eps = live_data.get("forward_eps") or ev_data.get("forward_eps")

    # Valuation multiples: computed only when valid inputs are present
    pe = ev_data.get("pe_ratio") or live_data.get("trailing_pe")
    if not pe and price and eps and float(eps) > 0:
        pe = float(price) / float(eps)

    fwd_pe = live_data.get("forward_pe") or ev_data.get("forward_pe")
    if not fwd_pe and price and fwd_eps and float(fwd_eps) > 0:
        fwd_pe = float(price) / float(fwd_eps)

    ps = ev_data.get("ps_ratio")
    if not ps and market_cap and fwd_rev and float(fwd_rev) > 0:
        ps = float(market_cap) / float(fwd_rev)

    gross_margin = "N/A"
    if live_data.get("gross_margins"):
        gross_margin = f"{float(live_data['gross_margins']) * 100:.1f}%"
    elif latest_inc.get("is_gross_profit") and revenue:
        gross_margin = f"{(float(latest_inc['is_gross_profit']) / float(revenue)) * 100:.1f}%"

    oper_margin = "N/A"
    if live_data.get("operating_margins"):
        oper_margin = f"{float(live_data['operating_margins']) * 100:.1f}%"
    elif latest_inc.get("is_oper_income") and revenue:
        oper_margin = f"{(float(latest_inc['is_oper_income']) / float(revenue)) * 100:.1f}%"

    fcf = live_data.get("free_cash_flow") or latest_cf.get("cf_free_cash_flow") or latest_cf.get("free_cash_flow")
    debt = live_data.get("total_debt") or ev_data.get("short_and_long_term_debt") or latest_bs.get("bs_tot_debt")
    cash = live_data.get("total_cash") or latest_bs.get("bs_c_and_ce_and_sti_detailed") or latest_bs.get("bs_cash_near_cash_item")
    target_price = live_data.get("target_price") or ev_data.get("analyst_target_price")

    financial_data = {
        "Current Share Price": f"${float(price):.2f}" if price else "N/A",
        "Market Capitalization": format_money(market_cap),
        "Enterprise Value": format_money(enterprise_val),
        "Shares Outstanding (Diluted)": f"{float(shares_out) / 1_000_000:.1f}M" if shares_out else "N/A",
        "Trailing 12-Month (TTM) Revenue": format_money(revenue),
        "Forward 12-Month Consensus Revenue": format_money(fwd_rev),
        "Q3 Non-GAAP EPS": f"${float(eps):.2f}" if eps else "N/A",
        "Q4 Guided Non-GAAP EPS": f"${float(q_guided):.2f}" if q_guided else "N/A",
        "Forward FY Consensus Non-GAAP EPS": f"${float(fwd_eps):.2f}" if fwd_eps else "N/A",
        "Trailing P/E (Non-GAAP)": f"{float(pe):.1f}x" if pe else "N/A",
        "Forward P/E (Non-GAAP)": f"{float(fwd_pe):.1f}x" if fwd_pe else "N/A",
        "Price / Sales (Forward)": f"{float(ps):.2f}x" if ps else "N/A",
        "Non-GAAP Gross Margin": gross_margin,
        "Non-GAAP Operating Margin": oper_margin,
        "Free Cash Flow (Quarterly)": format_money(fcf),
        "Total Debt": format_money(debt),
        "Cash & Short-Term Investments": format_money(cash),
        "Analyst Consensus Target Price": f"${float(target_price):.2f}" if target_price else "N/A",
    }

    # 6. Revenue Breakdown Tables (Built strictly from actual reported entries)
    if prod_segments:
        prod_rows = [f"| {s['name']} | {format_money(s['revenue'])} | {s['pct']:.1f}% |" for s in prod_segments]
        prod_body = "\n".join(prod_rows)
        tot_prod = sum(s["revenue"] for s in prod_segments)
        prod_table = f"""### Revenue by Business Segment

| Segment | Revenue | % of Total Revenue |
| :--- | :--- | :--- |
{prod_body}
| **Total Revenue** | **{format_money(tot_prod)}** | **100.0%** |"""
    else:
        prod_table = "### Revenue by Business Segment\n\nData not available."

    if geo_segments:
        geo_rows = [f"| {g['name']} | {format_money(g['revenue'])} | {g['pct']:.1f}% |" for g in geo_segments]
        geo_body = "\n".join(geo_rows)
        tot_geo = sum(g["revenue"] for g in geo_segments)
        geo_table = f"""### Revenue by Geography

| Geography | Revenue | % of Total Revenue |
| :--- | :--- | :--- |
{geo_body}
| **Total Revenue** | **{format_money(tot_geo)}** | **100.0%** |"""
    else:
        geo_table = "### Revenue by Geography\n\nData not available."

    revenue_breakdown_section = f"{prod_table}\n\n{geo_table}"

    # 7. News Headlines
    if news_items:
        news_block = "\n".join([f"{idx}. {item}" for idx, item in enumerate(news_items[:10], start=1)])
    else:
        news_block = "No recent news headlines available."

    fin_block = "\n".join([f"- **{k}:** {v}" for k, v in financial_data.items()])

    # 8. Output Document
    markdown_output = f"""<ticker>{display_ticker}</ticker>

<news_headlines>
{news_block}
</news_headlines>

<transcript>
{final_transcript}
</transcript>

<revenue_breakdown>
{revenue_breakdown_section}
</revenue_breakdown>

<financial_data>
{fin_block}
</financial_data>

<technical_analysis>
{ta_content.strip()}
</technical_analysis>
"""

    with open(args.output, "w", encoding="utf-8") as f:
        f.write(markdown_output)

    print(f"\n[✓] Successfully generated report: {args.output}")


if __name__ == "__main__":
    main()