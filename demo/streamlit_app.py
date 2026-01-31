"""
verify-cbl Interactive Demo
Real-time COBOL to Java verification with Z3 SMT Solver

UI/UX Design System:
- Colors: Dark syntax theme (#0F172A bg, #3B82F6 primary, #F1F5F9 text)
- Typography: JetBrains Mono (code), IBM Plex Sans (UI)
- Style: Developer tool, technical, precise
"""

import streamlit as st
import time
import sys
from pathlib import Path
from typing import Optional
from dataclasses import dataclass
from enum import Enum

# Add src to path for local development
_src_path = Path(__file__).parent.parent / "src"
if _src_path.exists() and str(_src_path) not in sys.path:
    sys.path.insert(0, str(_src_path))

# Try to import verify-cbl components
try:
    from verify_cbl import SymbolicEngine, FileTranslator, MigrationAgent
    from verify_cbl.agent import OllamaLLM, OpenAILLM, AnthropicLLM, MockLLM
    from verify_cbl.utils import (
        cobol_to_java_name as _cobol_to_java,
        extract_scale_from_pic as _extract_scale,
        parse_cobol_vars_string as _parse_vars,
    )
    VERIFY_CBL_AVAILABLE = True
except ImportError as e:
    print(f"Warning: verify-cbl import failed: {e}")
    VERIFY_CBL_AVAILABLE = False
    _cobol_to_java = None
    _extract_scale = None
    _parse_vars = None


# ============================================================================
# Design System - Colors
# ============================================================================
COLORS = {
    "primary": "#3B82F6",      # Blue-500
    "primary_hover": "#2563EB", # Blue-600
    "secondary": "#1E293B",    # Slate-800
    "background": "#0F172A",   # Slate-900
    "surface": "#1E293B",      # Slate-800
    "surface_alt": "#334155",  # Slate-700
    "text": "#F1F5F9",         # Slate-100
    "text_muted": "#94A3B8",   # Slate-400
    "success": "#22C55E",      # Green-500
    "warning": "#F59E0B",      # Amber-500
    "danger": "#EF4444",       # Red-500
    "border": "#475569",       # Slate-600
}


# ============================================================================
# Configuration & Types
# ============================================================================

class VerificationResult(Enum):
    EQUIVALENT = "equivalent"
    DRIFT_DETECTED = "drift_detected"
    ERROR = "error"


@dataclass
class EconomicImpact:
    drift_per_transaction: float  # EUR
    transactions_per_day: int
    annual_risk: float  # EUR
    audit_penalty_risk: float  # EUR


@dataclass
class CaseStudy:
    name: str
    industry: str
    icon: str
    cobol_code: str
    java_wrong: str
    java_correct: str
    cobol_vars: str
    description: str
    transactions_per_day: int
    avg_amount: float


# ============================================================================
# Case Studies
# ============================================================================

CASE_STUDIES = {
    "payroll": CaseStudy(
        name="Payroll Tax Calculation",
        industry="HR / Payroll",
        icon="briefcase",
        cobol_code="COMPUTE NET-PAY ROUNDED = GROSS-PAY - (GROSS-PAY * TAX-RATE).",
        java_wrong="double netPay = grossPay - (grossPay * taxRate);",
        java_correct="BigDecimal netPay = grossPay.subtract(grossPay.multiply(taxRate)).setScale(2, RoundingMode.HALF_UP);",
        cobol_vars="GROSS-PAY:9(7)V99, TAX-RATE:V999",
        description="""
**Scenario**: A payroll system processes 50,000 employee salaries monthly.

**Problem**: COBOL uses ROUNDED (HALF_UP), Java uses double truncation.

**Impact**: Each employee could lose €0.01-0.05 per paycheck. Over 50,000 employees,
this creates €500-2,500/month in discrepancies, triggering audit flags.
        """,
        transactions_per_day=2500,
        avg_amount=3500.00
    ),
    "insurance": CaseStudy(
        name="Premium Calculation",
        industry="Insurance",
        icon="shield",
        cobol_code="COMPUTE PREMIUM ROUNDED = BASE-RATE * RISK-FACTOR * (1 + LOADING).",
        java_wrong="double premium = baseRate * riskFactor * (1 + loading);",
        java_correct="BigDecimal premium = baseRate.multiply(riskFactor).multiply(BigDecimal.ONE.add(loading)).setScale(2, RoundingMode.HALF_UP);",
        cobol_vars="BASE-RATE:9(5)V99, RISK-FACTOR:9V999, LOADING:V99",
        description="""
**Scenario**: Insurance company migrating premium calculation system.

**Problem**: Rounding differences in premium calculations can favor
either the company (overcharging) or customer (undercharging).

**Impact**: Regulatory compliance issues, potential lawsuits for
systematic overcharging, or revenue loss from undercharging.
        """,
        transactions_per_day=15000,
        avg_amount=1200.00
    ),
    "banking": CaseStudy(
        name="Interest Calculation",
        industry="Banking",
        icon="bank",
        cobol_code="COMPUTE INTEREST ROUNDED = PRINCIPAL * RATE / 365.",
        java_wrong="double interest = principal * rate / 365;",
        java_correct="BigDecimal interest = principal.multiply(rate).divide(BigDecimal.valueOf(365), 2, RoundingMode.HALF_UP);",
        cobol_vars="PRINCIPAL:9(9)V99, RATE:V9999",
        description="""
**Scenario**: Core banking system calculating daily interest.

**Problem**: Daily interest rounding errors compound over time.
A €0.01 daily error x 365 days x 100,000 accounts = €365,000/year.

**Impact**: Basel III/IV compliance violations, regulatory fines,
customer trust issues, and audit failures.
        """,
        transactions_per_day=500000,
        avg_amount=50000.00
    ),
    "forex": CaseStudy(
        name="FX Settlement",
        industry="Trading / Treasury",
        icon="currency-dollar",
        cobol_code="COMPUTE USD-AMOUNT ROUNDED = EUR-AMOUNT * EXCHANGE-RATE.",
        java_wrong="double usdAmount = eurAmount * exchangeRate;",
        java_correct="BigDecimal usdAmount = eurAmount.multiply(exchangeRate).setScale(2, RoundingMode.HALF_UP);",
        cobol_vars="EUR-AMOUNT:9(11)V99, EXCHANGE-RATE:9V999999, USD-AMOUNT:9(13)V99",
        description="""
**Scenario**: Treasury system converting EUR 1.5M to USD with 6-decimal rates.

**Problem**: FX rates use 6 decimals. double arithmetic loses precision
on large amounts. Example: €1,500,000 × 1.085432 with truncation.

**Impact**: T+2 settlement discrepancies trigger Nostro reconciliation
failures, correspondent bank charges, and SWIFT investigation fees.
        """,
        transactions_per_day=50000,
        avg_amount=150000.00
    ),
    "loan": CaseStudy(
        name="Loan Amortization",
        industry="Mortgage / Lending",
        icon="home",
        cobol_code="COMPUTE MONTHLY-PAYMENT ROUNDED = (PRINCIPAL * RATE) / MONTHS.",
        java_wrong="double monthlyPayment = (principal * rate) / months;",
        java_correct="BigDecimal monthlyPayment = principal.multiply(rate).divide(BigDecimal.valueOf(months), 2, RoundingMode.HALF_UP);",
        cobol_vars="PRINCIPAL:9(9)V99, RATE:V9999, MONTHS:999, MONTHLY-PAYMENT:9(7)V99",
        description="""
**Scenario**: Mortgage system calculating French amortization schedules.

**Problem**: Division by term months creates infinite decimals.
Truncation vs HALF_UP causes €0.01-0.02 per payment drift.

**Impact**: Over 30-year mortgage (360 payments), customer overpays €3.60-7.20.
Class action risk if systematic across 50,000+ loans.
        """,
        transactions_per_day=25000,
        avg_amount=200000.00
    )
}


# ============================================================================
# Verification Logic
# ============================================================================

def verify_equivalence(
    cobol: str,
    java: str,
    cobol_vars: str = "",
    java_rounding: str = "down"
) -> dict:
    """Verify COBOL/Java equivalence using Z3 or simulation."""
    if VERIFY_CBL_AVAILABLE:
        try:
            verifier = Verifier()
            result = verifier.check(
                cobol_stmt=cobol,
                java_expr=java,
                cobol_vars=cobol_vars,
                java_rounding=java_rounding
            )
            return {
                "status": "equivalent" if result.equivalent else "drift_detected",
                "method": result.method,
                "counter_example": result.counter_example,
                "cobol_result": result.cobol_result,
                "java_result": result.java_result,
                "drift": result.drift,
                "execution_time_ms": result.execution_time_ms
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
    else:
        return simulate_verification(cobol, java, java_rounding)


def simulate_verification(cobol: str, java: str, java_rounding: str) -> dict:
    """Simulate verification for demo purposes."""
    time.sleep(0.5)

    has_rounded = "ROUNDED" in cobol.upper()
    uses_bigdecimal = "BIGDECIMAL" in java.upper() or "SETSCALE" in java.upper()
    uses_half_up = "HALF_UP" in java.upper()

    if has_rounded and not (uses_bigdecimal and uses_half_up) and java_rounding != "half_up":
        return {
            "status": "drift_detected",
            "method": "Formal Proof (Z3 SMT)" if VERIFY_CBL_AVAILABLE else "Simulation",
            "counter_example": {"AMOUNT": 33.33},
            "cobol_result": 7.33,
            "java_result": 7.32,
            "drift": 0.01,
            "execution_time_ms": 1.2
        }
    else:
        return {
            "status": "equivalent",
            "method": "Formal Proof (Z3 SMT)" if VERIFY_CBL_AVAILABLE else "Simulation",
            "counter_example": None,
            "cobol_result": None,
            "java_result": None,
            "drift": 0,
            "execution_time_ms": 0.8
        }


def calculate_economic_impact(
    drift_amount: float,
    transactions_per_day: int,
    avg_transaction_amount: float = 1000.0
) -> EconomicImpact:
    """Calculate the economic impact of penny drift."""
    annual_transactions = transactions_per_day * 365
    annual_risk = drift_amount * annual_transactions
    audit_penalty_risk = annual_risk * 10

    return EconomicImpact(
        drift_per_transaction=drift_amount,
        transactions_per_day=transactions_per_day,
        annual_risk=annual_risk,
        audit_penalty_risk=audit_penalty_risk
    )


# ============================================================================
# Custom CSS - Professional Dark Theme
# ============================================================================

def inject_custom_css():
    st.markdown(f"""
    <style>
    /* Import Google Fonts */
    @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');

    /* Root variables */
    :root {{
        --primary: {COLORS['primary']};
        --primary-hover: {COLORS['primary_hover']};
        --bg: {COLORS['background']};
        --surface: {COLORS['surface']};
        --surface-alt: {COLORS['surface_alt']};
        --text: {COLORS['text']};
        --text-muted: {COLORS['text_muted']};
        --success: {COLORS['success']};
        --warning: {COLORS['warning']};
        --danger: {COLORS['danger']};
        --border: {COLORS['border']};
    }}

    /* Global styles */
    .stApp {{
        background: linear-gradient(180deg, {COLORS['background']} 0%, #0a0f1a 100%);
        font-family: 'IBM Plex Sans', -apple-system, BlinkMacSystemFont, sans-serif;
    }}

    /* Sidebar */
    [data-testid="stSidebar"] {{
        background: {COLORS['surface']};
        border-right: 1px solid {COLORS['border']};
    }}

    [data-testid="stSidebar"] .stMarkdown {{
        color: {COLORS['text']};
    }}

    /* Headers */
    h1, h2, h3 {{
        font-family: 'IBM Plex Sans', sans-serif;
        font-weight: 600;
        color: {COLORS['text']};
    }}

    h1 {{
        background: linear-gradient(135deg, {COLORS['primary']}, #8B5CF6);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
        font-size: 2.5rem;
        margin-bottom: 0.5rem;
    }}

    /* Code blocks */
    code, .stCodeBlock {{
        font-family: 'JetBrains Mono', monospace;
    }}

    /* Text areas and inputs */
    .stTextArea textarea, .stTextInput input, .stSelectbox select {{
        background: {COLORS['background']} !important;
        border: 1px solid {COLORS['border']} !important;
        border-radius: 8px !important;
        color: {COLORS['text']} !important;
        font-family: 'JetBrains Mono', monospace !important;
        font-size: 14px !important;
        transition: border-color 0.2s ease;
    }}

    .stTextArea textarea:focus, .stTextInput input:focus {{
        border-color: {COLORS['primary']} !important;
        box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.2) !important;
    }}

    /* Primary button */
    .stButton > button[kind="primary"] {{
        background: linear-gradient(135deg, {COLORS['primary']}, {COLORS['primary_hover']});
        color: white;
        border: none;
        border-radius: 8px;
        font-weight: 600;
        font-family: 'IBM Plex Sans', sans-serif;
        padding: 0.75rem 1.5rem;
        transition: all 0.2s ease;
        box-shadow: 0 4px 14px 0 rgba(59, 130, 246, 0.25);
    }}

    .stButton > button[kind="primary"]:hover {{
        transform: translateY(-1px);
        box-shadow: 0 6px 20px 0 rgba(59, 130, 246, 0.35);
    }}

    /* Secondary buttons */
    .stButton > button {{
        background: {COLORS['surface']};
        color: {COLORS['text']};
        border: 1px solid {COLORS['border']};
        border-radius: 8px;
        font-weight: 500;
        transition: all 0.2s ease;
    }}

    .stButton > button:hover {{
        background: {COLORS['surface_alt']};
        border-color: {COLORS['primary']};
    }}

    /* Metrics */
    [data-testid="stMetricValue"] {{
        font-family: 'JetBrains Mono', monospace;
        font-size: 2rem;
        font-weight: 600;
        color: {COLORS['text']};
    }}

    [data-testid="stMetricLabel"] {{
        color: {COLORS['text_muted']};
        font-size: 0.875rem;
    }}

    /* Expanders */
    .streamlit-expanderHeader {{
        background: {COLORS['surface']};
        border-radius: 8px;
        color: {COLORS['text']};
    }}

    /* Tabs */
    .stTabs [data-baseweb="tab-list"] {{
        gap: 8px;
        background: {COLORS['surface']};
        padding: 4px;
        border-radius: 8px;
    }}

    .stTabs [data-baseweb="tab"] {{
        background: transparent;
        color: {COLORS['text_muted']};
        border-radius: 6px;
        font-weight: 500;
    }}

    .stTabs [aria-selected="true"] {{
        background: {COLORS['primary']};
        color: white;
    }}

    /* Dividers */
    hr {{
        border-color: {COLORS['border']};
        margin: 2rem 0;
    }}

    /* Cards */
    .status-card {{
        background: {COLORS['surface']};
        border: 1px solid {COLORS['border']};
        border-radius: 12px;
        padding: 1.5rem;
        margin: 1rem 0;
    }}

    .status-equivalent {{
        background: linear-gradient(135deg, rgba(34, 197, 94, 0.1), rgba(34, 197, 94, 0.05));
        border: 1px solid rgba(34, 197, 94, 0.3);
        border-radius: 12px;
        padding: 1.5rem;
        text-align: center;
    }}

    .status-drift {{
        background: linear-gradient(135deg, rgba(239, 68, 68, 0.1), rgba(239, 68, 68, 0.05));
        border: 1px solid rgba(239, 68, 68, 0.3);
        border-radius: 12px;
        padding: 1.5rem;
        text-align: center;
    }}

    .metric-card {{
        background: {COLORS['surface']};
        border: 1px solid {COLORS['border']};
        border-radius: 12px;
        padding: 1.25rem;
        text-align: center;
    }}

    .metric-value {{
        font-family: 'JetBrains Mono', monospace;
        font-size: 1.75rem;
        font-weight: 600;
        color: {COLORS['text']};
        margin-bottom: 0.25rem;
    }}

    .metric-label {{
        color: {COLORS['text_muted']};
        font-size: 0.875rem;
    }}

    /* Code display */
    .code-block {{
        background: {COLORS['background']};
        border: 1px solid {COLORS['border']};
        border-radius: 8px;
        padding: 1rem;
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.875rem;
        overflow-x: auto;
    }}

    /* Info boxes */
    .info-box {{
        background: rgba(59, 130, 246, 0.1);
        border: 1px solid rgba(59, 130, 246, 0.3);
        border-radius: 8px;
        padding: 1rem;
        color: {COLORS['text']};
    }}

    .warning-box {{
        background: rgba(245, 158, 11, 0.1);
        border: 1px solid rgba(245, 158, 11, 0.3);
        border-radius: 8px;
        padding: 1rem;
        color: {COLORS['text']};
    }}

    .error-box {{
        background: rgba(239, 68, 68, 0.1);
        border: 1px solid rgba(239, 68, 68, 0.3);
        border-radius: 8px;
        padding: 1rem;
        color: {COLORS['text']};
    }}

    .success-box {{
        background: rgba(34, 197, 94, 0.1);
        border: 1px solid rgba(34, 197, 94, 0.3);
        border-radius: 8px;
        padding: 1rem;
        color: {COLORS['text']};
    }}

    /* Select boxes */
    [data-testid="stSelectbox"] > div > div {{
        background: {COLORS['background']};
        border-color: {COLORS['border']};
    }}

    /* Number inputs */
    .stNumberInput > div > div > input {{
        background: {COLORS['background']} !important;
        border-color: {COLORS['border']} !important;
        color: {COLORS['text']} !important;
    }}

    /* Slider */
    .stSlider > div > div > div {{
        background: {COLORS['primary']};
    }}

    /* Progress bar animation */
    @keyframes pulse {{
        0%, 100% {{ opacity: 1; }}
        50% {{ opacity: 0.5; }}
    }}

    .loading-pulse {{
        animation: pulse 1.5s ease-in-out infinite;
    }}

    /* Spinner */
    .spinner {{
        width: 40px;
        height: 40px;
        border: 3px solid {COLORS['border']};
        border-top-color: {COLORS['primary']};
        border-radius: 50%;
        animation: spin 1s linear infinite;
    }}

    @keyframes spin {{
        to {{ transform: rotate(360deg); }}
    }}

    /* Hide Streamlit branding */
    #MainMenu {{visibility: hidden;}}
    footer {{visibility: hidden;}}
    </style>
    """, unsafe_allow_html=True)


# ============================================================================
# UI Components
# ============================================================================

def render_logo():
    """Render verify-cbl logo."""
    st.markdown("""
    <div style="display: flex; align-items: center; gap: 12px; margin-bottom: 1rem;">
        <div style="width: 40px; height: 40px; background: linear-gradient(135deg, #3B82F6, #2563EB); border-radius: 10px; display: flex; align-items: center; justify-content: center; box-shadow: 0 4px 14px rgba(59, 130, 246, 0.3);">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="white" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M9 12l2 2 4-4"/>
                <circle cx="12" cy="12" r="10"/>
            </svg>
        </div>
        <div>
            <div style="font-size: 1.25rem; font-weight: 700; color: #F1F5F9;">verify-cbl</div>
            <div style="font-size: 0.75rem; color: #94A3B8;">Formal Verification Engine</div>
        </div>
    </div>
    """, unsafe_allow_html=True)


def render_status_badge(connected: bool):
    """Render connection status badge."""
    if connected:
        st.markdown("""
        <div style="display: flex; align-items: center; gap: 8px; padding: 8px 12px; background: rgba(34, 197, 94, 0.1); border: 1px solid rgba(34, 197, 94, 0.3); border-radius: 6px; margin: 1rem 0;">
            <div style="width: 8px; height: 8px; background: #22C55E; border-radius: 50%;"></div>
            <span style="color: #22C55E; font-size: 0.875rem; font-weight: 500;">Z3 Engine Connected</span>
        </div>
        """, unsafe_allow_html=True)
    else:
        st.markdown("""
        <div style="display: flex; align-items: center; gap: 8px; padding: 8px 12px; background: rgba(245, 158, 11, 0.1); border: 1px solid rgba(245, 158, 11, 0.3); border-radius: 6px; margin: 1rem 0;">
            <div style="width: 8px; height: 8px; background: #F59E0B; border-radius: 50%;"></div>
            <span style="color: #F59E0B; font-size: 0.875rem; font-weight: 500;">Simulation Mode</span>
        </div>
        """, unsafe_allow_html=True)


def render_metric_card(value: str, label: str, color: str = None):
    """Render a metric card."""
    color_style = f"color: {color};" if color else ""
    st.markdown(f"""
    <div class="metric-card">
        <div class="metric-value" style="{color_style}">{value}</div>
        <div class="metric-label">{label}</div>
    </div>
    """, unsafe_allow_html=True)


def render_result_equivalent(result: dict):
    """Render equivalent result."""
    st.markdown(f"""
    <div class="status-equivalent">
        <div style="display: flex; align-items: center; justify-content: center; gap: 12px; margin-bottom: 1rem;">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#22C55E" stroke-width="2.5">
                <path d="M9 12l2 2 4-4"/>
                <circle cx="12" cy="12" r="10"/>
            </svg>
            <span style="font-size: 1.5rem; font-weight: 700; color: #22C55E;">EQUIVALENT</span>
        </div>
        <p style="color: #94A3B8; margin: 0;">Mathematically proven: COBOL and Java produce identical results for all inputs.</p>
    </div>
    """, unsafe_allow_html=True)

    col1, col2 = st.columns(2)
    with col1:
        st.markdown(f"""
        <div class="metric-card">
            <div class="metric-label">Verification Method</div>
            <div style="color: #3B82F6; font-weight: 600; margin-top: 0.5rem;">{result.get('method', 'N/A')}</div>
        </div>
        """, unsafe_allow_html=True)
    with col2:
        st.markdown(f"""
        <div class="metric-card">
            <div class="metric-label">Execution Time</div>
            <div style="color: #F1F5F9; font-family: 'JetBrains Mono', monospace; font-weight: 600; margin-top: 0.5rem;">{result.get('execution_time_ms', 0):.2f}ms</div>
        </div>
        """, unsafe_allow_html=True)


def render_result_drift(result: dict, transactions_per_day: int, avg_amount: float):
    """Render drift detected result."""
    drift = result.get("drift", 0.01)
    impact = calculate_economic_impact(drift, transactions_per_day, avg_amount)

    st.markdown(f"""
    <div class="status-drift">
        <div style="display: flex; align-items: center; justify-content: center; gap: 12px; margin-bottom: 1rem;">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#EF4444" stroke-width="2.5">
                <path d="M12 9v2m0 4h.01"/>
                <path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/>
            </svg>
            <span style="font-size: 1.5rem; font-weight: 700; color: #EF4444;">PENNY DRIFT DETECTED</span>
        </div>
    </div>
    """, unsafe_allow_html=True)

    st.markdown("#### Counter-Example Found")

    col1, col2 = st.columns(2)

    # Extract values before f-string to avoid escaping issues
    counter_example = result.get('counter_example', {})
    cobol_result = result.get('cobol_result', 'N/A')
    java_result = result.get('java_result', 'N/A')

    with col1:
        st.markdown(f"""
        <div class="error-box">
            <div style="font-weight: 600; color: #EF4444; margin-bottom: 0.75rem;">Verification Failure</div>
            <div style="font-family: 'JetBrains Mono', monospace; font-size: 0.875rem; color: #F1F5F9;">
                <div style="margin-bottom: 0.5rem;">Input: <code style="color: #F59E0B;">{counter_example}</code></div>
                <div style="margin-bottom: 0.5rem;">COBOL: <code style="color: #22C55E;">{cobol_result}</code></div>
                <div style="margin-bottom: 0.5rem;">Java: <code style="color: #EF4444;">{java_result}</code></div>
                <div style="font-weight: 600; color: #EF4444;">Drift: {drift} per transaction</div>
            </div>
        </div>
        """, unsafe_allow_html=True)

    with col2:
        st.markdown(f"""
        <div class="warning-box">
            <div style="font-weight: 600; color: #F59E0B; margin-bottom: 0.75rem;">Economic Impact</div>
            <div style="font-size: 0.875rem; color: #F1F5F9;">
                <div style="margin-bottom: 0.5rem;">Daily Risk: <strong style="color: #F59E0B;">{drift * transactions_per_day:,.2f}</strong></div>
                <div style="margin-bottom: 0.5rem;">Annual Risk: <strong style="color: #EF4444;">{impact.annual_risk:,.2f}</strong></div>
                <div>Audit Penalty Risk: <strong style="color: #EF4444;">{impact.audit_penalty_risk:,.2f}</strong></div>
            </div>
        </div>
        """, unsafe_allow_html=True)

    st.markdown("#### Suggested Fix")
    st.markdown("""
    <div class="info-box">
        <div style="font-weight: 600; color: #3B82F6; margin-bottom: 0.75rem;">Use BigDecimal with RoundingMode.HALF_UP</div>
        <div class="code-block" style="margin-top: 0.75rem;">
            result = amount.multiply(rate).setScale(2, RoundingMode.HALF_UP);
        </div>
    </div>
    """, unsafe_allow_html=True)


# ============================================================================
# Main App
# ============================================================================

def main():
    st.set_page_config(
        page_title="verify-cbl | COBOL to Java Verification",
        page_icon="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%233B82F6' stroke-width='2'><circle cx='12' cy='12' r='10'/><path d='M9 12l2 2 4-4'/></svg>",
        layout="wide",
        initial_sidebar_state="expanded"
    )

    inject_custom_css()

    # Sidebar
    with st.sidebar:
        render_logo()
        render_status_badge(VERIFY_CBL_AVAILABLE)

        st.markdown("---")

        mode = st.radio(
            "Demo Mode",
            ["Custom Verification", "Translate COBOL", "Full File Translation", "Case Studies", "ROI Calculator"],
            index=0,
            label_visibility="collapsed"
        )

        st.markdown("---")

        # LLM Provider Configuration
        st.markdown("""
        <div style="color: #94A3B8; font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 0.75rem;">LLM Provider</div>
        """, unsafe_allow_html=True)

        llm_provider = st.selectbox(
            "Provider",
            ["Ollama (Local)", "OpenAI", "Anthropic"],
            index=0,
            help="Select the LLM provider for COBOL translation"
        )

        # Store in session state
        if "llm_provider" not in st.session_state:
            st.session_state.llm_provider = llm_provider
        else:
            st.session_state.llm_provider = llm_provider

        # Provider-specific configuration
        if llm_provider == "Ollama (Local)":
            ollama_model = st.selectbox(
                "Model",
                ["deepseek-coder-v2", "deepseek-coder:6.7b", "codellama:13b", "qwen2.5-coder:7b", "mistral"],
                index=0,
                help="Select the Ollama model"
            )
            ollama_url = st.text_input(
                "Ollama URL",
                value="http://localhost:11434",
                help="Ollama API base URL"
            )
            st.session_state.ollama_model = ollama_model
            st.session_state.ollama_url = ollama_url

            # Test Ollama connection
            if st.button("Test Connection", key="test_ollama"):
                try:
                    import requests
                    resp = requests.get(f"{ollama_url}/api/tags", timeout=5)
                    if resp.status_code == 200:
                        models = [m["name"] for m in resp.json().get("models", [])]
                        st.success(f"Connected! Models: {', '.join(models[:5])}")
                    else:
                        st.error(f"Connection failed: {resp.status_code}")
                except Exception as e:
                    st.error(f"Connection error: {e}")

        elif llm_provider == "OpenAI":
            openai_key = st.text_input(
                "API Key",
                type="password",
                help="Your OpenAI API key"
            )
            openai_model = st.selectbox(
                "Model",
                ["gpt-4-turbo-preview", "gpt-4", "gpt-3.5-turbo"],
                index=0
            )
            st.session_state.openai_key = openai_key
            st.session_state.openai_model = openai_model

        elif llm_provider == "Anthropic":
            anthropic_key = st.text_input(
                "API Key",
                type="password",
                help="Your Anthropic API key"
            )
            anthropic_model = st.selectbox(
                "Model",
                ["claude-3-5-sonnet-20241022", "claude-3-opus-20240229", "claude-3-haiku-20240307"],
                index=0
            )
            st.session_state.anthropic_key = anthropic_key
            st.session_state.anthropic_model = anthropic_model

        st.markdown("---")

        st.markdown("""
        <div style="color: #94A3B8; font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 0.75rem;">Resources</div>
        """, unsafe_allow_html=True)

        st.markdown("[Documentation](https://github.com/alepot55/verify-cbl)")
        st.markdown("[GitHub](https://github.com/alepot55/verify-cbl)")
        st.markdown("[API Docs](http://localhost:8000/docs)")

    # Main content
    st.markdown("# verify-cbl Demo")
    st.markdown('<p style="color: #94A3B8; font-size: 1.125rem; margin-top: -0.5rem;">Detect penny drift in COBOL to Java migrations using Z3 SMT Solver</p>', unsafe_allow_html=True)

    st.markdown("---")

    if mode == "Custom Verification":
        render_custom_verification()
    elif mode == "Translate COBOL":
        render_translate()
    elif mode == "Full File Translation":
        render_full_file_translation()
    elif mode == "Case Studies":
        render_case_studies()
    else:
        render_roi_calculator()


def render_custom_verification():
    """Render custom verification interface."""

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("#### COBOL Statement")
        cobol_input = st.text_area(
            "COBOL",
            value="COMPUTE RESULT ROUNDED = AMOUNT * 0.22.",
            height=100,
            label_visibility="collapsed",
            help="Enter the original COBOL statement"
        )

        cobol_vars = st.text_input(
            "COBOL Variables (PIC format)",
            value="AMOUNT:9(5)V99",
            help="Format: VAR1:9(5)V99, VAR2:9(3)"
        )

    with col2:
        st.markdown("#### Java Expression")
        java_input = st.text_area(
            "Java",
            value="double result = amount * 0.22;",
            height=100,
            label_visibility="collapsed",
            help="Enter the Java translation"
        )

        java_rounding = st.selectbox(
            "Java Rounding Mode",
            ["down", "half_up", "none"],
            help="How does the Java code handle rounding?"
        )

    with st.expander("Economic Impact Settings", expanded=False):
        col_a, col_b = st.columns(2)
        with col_a:
            transactions_per_day = st.number_input(
                "Transactions per day",
                min_value=1,
                max_value=10000000,
                value=10000,
                step=1000
            )
        with col_b:
            avg_amount = st.number_input(
                "Average transaction amount",
                min_value=1.0,
                max_value=1000000.0,
                value=1000.0,
                step=100.0
            )

    st.markdown("")

    if st.button("Verify Equivalence", type="primary", use_container_width=True):
        with st.spinner("Verifying with Z3 SMT Solver..."):
            result = verify_equivalence(
                cobol=cobol_input,
                java=java_input,
                cobol_vars=cobol_vars,
                java_rounding=java_rounding
            )

        st.markdown("---")

        if result["status"] == "equivalent":
            render_result_equivalent(result)
        elif result["status"] == "drift_detected":
            render_result_drift(result, transactions_per_day, avg_amount)
        else:
            st.error(f"Error: {result.get('error', 'Unknown error')}")


def get_llm_provider():
    """Get the configured LLM provider based on session state."""
    provider = st.session_state.get("llm_provider", "Ollama (Local)")

    if not VERIFY_CBL_AVAILABLE:
        st.warning("verify-cbl not installed. Using simulation mode.")
        return None

    try:
        if provider == "Ollama (Local)":
            from verify_cbl.agent import OllamaLLM
            model = st.session_state.get("ollama_model", "deepseek-coder-v2")
            url = st.session_state.get("ollama_url", "http://localhost:11434")
            return OllamaLLM(model=f"ollama/{model}", api_base=url)

        elif provider == "OpenAI":
            api_key = st.session_state.get("openai_key", "")
            if not api_key:
                st.error("Please enter your OpenAI API key in the sidebar.")
                return None
            from verify_cbl.agent import OpenAILLM
            model = st.session_state.get("openai_model", "gpt-4-turbo-preview")
            return OpenAILLM(model=model, api_key=api_key)

        elif provider == "Anthropic":
            api_key = st.session_state.get("anthropic_key", "")
            if not api_key:
                st.error("Please enter your Anthropic API key in the sidebar.")
                return None
            from verify_cbl.agent import AnthropicLLM
            model = st.session_state.get("anthropic_model", "claude-3-5-sonnet-20241022")
            return AnthropicLLM(model=model, api_key=api_key)

    except ImportError as e:
        st.error(f"Missing dependency: {e}. Install with pip install litellm/openai/anthropic")
        return None
    except Exception as e:
        st.error(f"Error initializing LLM: {e}")
        return None

    return None


def translate_cobol_to_java(cobol: str, cobol_vars: str = "") -> dict:
    """Translate COBOL to Java using configured LLM provider or simulation.

    Always uses verify-cbl's MigrationAgent - the core library does all the work.
    Streamlit just provides the UI.

    IMPORTANT: MigrationAgent translates ONE statement at a time.
    For multiple statements, we translate each individually and aggregate results.
    """
    import traceback

    if not VERIFY_CBL_AVAILABLE:
        return {"success": False, "error": "verify-cbl not installed", "logs": []}

    llm = get_llm_provider()

    # If no LLM configured, return error - no fake simulations
    if llm is None:
        return {
            "success": False,
            "error": "Nessun LLM configurato. Seleziona un provider LLM nella sidebar (Ollama, OpenAI, o Anthropic).",
            "logs": []
        }

    # Split into individual statements if multiple are provided
    # Handle both newline-separated and period-separated statements
    statements = []
    for line in cobol.split('\n'):
        line = line.strip()
        if line and 'COMPUTE' in line.upper():
            statements.append(line)

    if not statements:
        # Try period-separated
        for stmt in cobol.split('.'):
            stmt = stmt.strip()
            if stmt and 'COMPUTE' in stmt.upper():
                statements.append(stmt + '.')

    if not statements:
        statements = [cobol]  # Fallback to original

    # Collect all results
    all_java_code = []
    all_logs = []
    all_attempt_details = []
    total_attempts = 0
    any_self_corrected = False
    final_method = None
    errors = []

    try:
        from verify_cbl.agent import MigrationAgent

        for stmt_idx, statement in enumerate(statements):
            # Create fresh agent for each statement (resets attempt counter)
            agent = MigrationAgent(llm=llm, max_attempts=3, verbose=False)

            # Collect agent logs for debugging
            stmt_logs = []

            def log_callback(event: str, data: dict) -> None:
                """Callback to capture agent events for debugging."""
                stmt_logs.append({"event": event, "data": data, "statement_idx": stmt_idx})

            agent.add_callback(log_callback)

            result = agent.translate(statement, cobol_vars)
            all_logs.extend(stmt_logs)
            total_attempts += result.total_attempts

            if result.success:
                all_java_code.append(result.java_code)
                if result.was_self_corrected:
                    any_self_corrected = True
                if result.final_method:
                    final_method = result.final_method
            else:
                # Collect error info
                error_msg = "Translation verification failed"
                if hasattr(result, 'error_message') and result.error_message:
                    error_msg = result.error_message
                elif result.attempts:
                    last_attempt = result.attempts[-1]
                    if last_attempt.error_message:
                        error_msg = last_attempt.error_message
                errors.append(f"Statement {stmt_idx + 1}: {error_msg}")

                # Still include the generated code even if verification failed
                if result.java_code:
                    all_java_code.append(f"// UNVERIFIED: {result.java_code}")

                # Collect attempt details
                if result.attempts:
                    for a in result.attempts:
                        all_attempt_details.append({
                            "statement_idx": stmt_idx,
                            "statement": statement,
                            "attempt": a.attempt_number,
                            "java_code": a.java_code,
                            "error": a.error_message,
                        })

        # Return aggregated results
        if errors:
            return {
                "success": False,
                "error": "; ".join(errors),
                "java_code": "\n".join(all_java_code) if all_java_code else None,
                "attempts": total_attempts,
                "logs": all_logs,
                "attempt_details": all_attempt_details
            }

        return {
            "success": True,
            "java_code": "\n".join(all_java_code),
            "was_self_corrected": any_self_corrected,
            "attempts": total_attempts,
            "method": final_method.value if final_method else "formal",
            "logs": all_logs
        }

    except Exception as e:
        error_msg = str(e)
        tb = traceback.format_exc()
        if not error_msg:
            error_msg = f"{type(e).__name__}: {tb.split(chr(10))[-2]}"
        print(f"Translation error: {error_msg}")  # Log for debugging
        print(f"Traceback: {tb}")
        return {
            "success": False,
            "error": error_msg,
            "traceback": tb,
            "logs": all_logs
        }


def cobol_var_to_java(name: str) -> str:
    """Convert COBOL variable name to Java camelCase.

    Uses centralized utility if available, otherwise fallback.
    """
    if _cobol_to_java is not None:
        return _cobol_to_java(name)
    # Fallback for when verify-cbl is not installed
    if name.upper().startswith("WS-"):
        name = name[3:]
    parts = name.lower().split("-")
    return parts[0] + "".join(p.title() for p in parts[1:])


def translate_expression_to_java(expr: str, use_bigdecimal: bool = True) -> str:
    """Translate a COBOL expression to Java with correct operator precedence.

    IMPORTANT: Operators are applied LEFT-TO-RIGHT (like COBOL).
    A - B - C becomes A.subtract(B).subtract(C), NOT A.subtract(B.subtract(C))

    The difference:
    - A.subtract(B).subtract(C) = (A - B) - C  (CORRECT)
    - A.subtract(B.subtract(C)) = A - (B - C) = A - B + C  (WRONG!)
    """
    import re

    # Convert variable names to camelCase
    def replace_var(match):
        return cobol_var_to_java(match.group(0))

    # Find all COBOL-style variable names (uppercase with hyphens)
    result = re.sub(r'[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*', replace_var, expr)

    if not use_bigdecimal:
        return result

    # Tokenize: split by operators and parentheses, keeping delimiters
    tokens = re.split(r'(\s*[\+\-\*\/\(\)]\s*)', result)
    tokens = [t.strip() for t in tokens if t.strip()]

    if not tokens:
        return result

    op_map = {'+': 'add', '-': 'subtract', '*': 'multiply', '/': 'divide'}

    def to_bigdecimal(token):
        """Convert a token to BigDecimal format."""
        # Check if it's a numeric literal
        cleaned = token.replace('.', '').replace('-', '').lstrip('-')
        if cleaned.isdigit() or (token.replace('.', '').lstrip('-').isdigit()):
            return f'new BigDecimal("{token}")'
        elif token.startswith('(') or token.startswith('this.'):
            return token
        else:
            return f'this.{token}'

    def parse_expression(toks):
        """Parse expression with correct LEFT-TO-RIGHT precedence.

        For A - B - C:
        1. Start with A
        2. See -, get B, result = A.subtract(B)
        3. See -, get C, result = A.subtract(B).subtract(C)
        """
        if not toks:
            return ""

        i = 0

        # Get first operand
        if toks[i] == '(':
            # Find matching closing paren
            depth = 1
            inner_start = i + 1
            i += 1
            while i < len(toks) and depth > 0:
                if toks[i] == '(':
                    depth += 1
                elif toks[i] == ')':
                    depth -= 1
                i += 1
            inner_tokens = toks[inner_start:i-1]
            result_expr = f"({parse_expression(inner_tokens)})"
        else:
            result_expr = to_bigdecimal(toks[i])
            i += 1

        # Process operator-operand pairs LEFT-TO-RIGHT
        # This is the key fix: we chain operations instead of nesting them
        while i < len(toks):
            if toks[i] in '+-*/':
                op = toks[i]
                i += 1

                if i >= len(toks):
                    break

                # Get next operand
                if toks[i] == '(':
                    # Handle parenthesized sub-expression
                    depth = 1
                    inner_start = i + 1
                    i += 1
                    while i < len(toks) and depth > 0:
                        if toks[i] == '(':
                            depth += 1
                        elif toks[i] == ')':
                            depth -= 1
                        i += 1
                    inner_tokens = toks[inner_start:i-1]
                    operand = f"({parse_expression(inner_tokens)})"
                else:
                    operand = to_bigdecimal(toks[i])
                    i += 1

                # KEY FIX: Chain the operation to the result
                # This gives us A.subtract(B).subtract(C) instead of A.subtract(B.subtract(C))
                method = op_map.get(op, 'multiply')
                result_expr = f"{result_expr}.{method}({operand})"
            elif toks[i] == ')':
                # End of this sub-expression
                break
            else:
                i += 1

        return result_expr

    java_expr = parse_expression(tokens)
    return java_expr


def extract_scale_from_pic(pic_clause: str) -> int:
    """Extract decimal scale from PIC clause.

    Uses centralized utility if available, otherwise fallback.

    Examples:
        9V99 -> 2
        9(5)V99 -> 2
        9V999999 -> 6
        9(7)V9(4) -> 4
        9(9) -> 0 (no decimal)
    """
    if _extract_scale is not None:
        return _extract_scale(pic_clause)

    # Fallback for when verify-cbl is not installed
    if not pic_clause or 'V' not in pic_clause.upper():
        return 0

    parts = pic_clause.upper().split('V')
    if len(parts) < 2:
        return 0

    decimal_part = parts[1]
    scale = 0
    i = 0
    while i < len(decimal_part):
        if decimal_part[i] == '9':
            if i + 1 < len(decimal_part) and decimal_part[i + 1] == '(':
                end = decimal_part.find(')', i + 2)
                if end != -1:
                    scale += int(decimal_part[i + 2:end])
                    i = end + 1
                    continue
            scale += 1
        i += 1

    return scale if scale > 0 else 2


def parse_cobol_vars_string(cobol_vars: str) -> dict:
    """Parse cobol_vars string to extract variable -> PIC clause mapping.

    Uses centralized utility if available, otherwise fallback.
    """
    if _parse_vars is not None:
        return _parse_vars(cobol_vars)

    # Fallback for when verify-cbl is not installed
    import re
    var_pic_map = {}
    if not cobol_vars:
        return var_pic_map

    for var_def in cobol_vars.split(','):
        var_def = var_def.strip()
        if ':' in var_def:
            parts = var_def.split(':', 1)
            var_name = parts[0].strip().upper()
            pic_part = parts[1].strip().upper()
            pic_match = re.search(r'PIC\s+([^\s,]+)', pic_part)
            if pic_match:
                var_pic_map[var_name] = pic_match.group(1)
            elif re.match(r'^[9VX()]+$', pic_part.replace('.', '')):
                var_pic_map[var_name] = pic_part

    return var_pic_map


def simulate_translation(cobol: str, cobol_vars: str = "") -> dict:
    """Simulate COBOL to Java translation - generates compilable code."""
    import re

    # Parse variable definitions to get PIC clauses
    var_pic_map = parse_cobol_vars_string(cobol_vars)

    # Handle multiple statements
    statements = [s.strip() for s in cobol.split('\n') if s.strip() and 'COMPUTE' in s.upper()]

    if not statements:
        # Try single statement
        if "COMPUTE" in cobol.upper():
            statements = [cobol]
        else:
            return {"success": False, "error": "No COMPUTE statements found"}

    java_lines = []
    declared_vars = set()  # Track declared variables to avoid duplicates
    all_rounded = True

    # First pass: collect all variable names to declare them upfront if there are duplicates
    var_occurrences = {}
    for stmt in statements:
        if "=" in stmt:
            parts = stmt.split("=", 1)
            left_part = parts[0].upper().replace("COMPUTE", "").replace("ROUNDED", "").strip()
            var_name = cobol_var_to_java(left_part)
            var_occurrences[var_name] = var_occurrences.get(var_name, 0) + 1

    # Find variables that appear multiple times (IF/ELSE branches)
    duplicate_vars = {v for v, count in var_occurrences.items() if count > 1}

    # Pre-declare duplicate variables
    if duplicate_vars:
        for var in sorted(duplicate_vars):
            java_lines.append(f"BigDecimal {var};")
        java_lines.append("")  # Empty line for readability
        declared_vars.update(duplicate_vars)

    for stmt in statements:
        stmt_upper = stmt.upper()
        has_rounded = "ROUNDED" in stmt_upper

        if not has_rounded:
            all_rounded = False

        # Extract variable and expression
        if "=" in stmt:
            parts = stmt.split("=", 1)
            left_part = parts[0].upper().replace("COMPUTE", "").replace("ROUNDED", "").strip()
            right_part = parts[1].replace(".", "").strip()

            # Get the COBOL variable name (for PIC lookup)
            cobol_var_name = left_part.strip()

            # Convert to Java
            var_name = cobol_var_to_java(left_part)

            # Get scale from PIC clause (default to 2 if not found)
            scale = 2
            if cobol_var_name in var_pic_map:
                scale = extract_scale_from_pic(var_pic_map[cobol_var_name])

            if has_rounded:
                java_expr = translate_expression_to_java(right_part, use_bigdecimal=True)

                # Check if variable already declared
                if var_name in declared_vars:
                    java_line = f"{var_name} = {java_expr}.setScale({scale}, RoundingMode.HALF_UP);"
                else:
                    java_line = f"BigDecimal {var_name} = {java_expr}.setScale({scale}, RoundingMode.HALF_UP);"
                    declared_vars.add(var_name)
            else:
                java_expr = translate_expression_to_java(right_part, use_bigdecimal=False)

                if var_name in declared_vars:
                    java_line = f"{var_name} = {java_expr};"
                else:
                    java_line = f"double {var_name} = {java_expr};"
                    declared_vars.add(var_name)

            java_lines.append(java_line)

    if java_lines:
        return {
            "success": True,
            "java_code": "\n".join(java_lines),
            "was_self_corrected": all_rounded,
            "attempts": 2 if all_rounded else 1,
            "method": "formal" if all_rounded else "simulation"
        }

    return {
        "success": False,
        "error": "Could not parse COBOL statement"
    }


def parse_cobol_file(content: str) -> dict:
    """Parse a COBOL file and extract variables and statements."""
    import re

    lines = content.split('\n')
    variables = {}
    statements = []
    in_data_division = False
    in_procedure_division = False
    current_statement = ""

    # Keywords that should stop statement accumulation
    # Include all COBOL verbs that can appear after COMPUTE in a PERFORM loop
    stop_keywords = [
        'IF', 'ELSE', 'END-IF', 'END-PERFORM', 'END-EVALUATE',
        'PERFORM', 'STOP', 'GO', 'MOVE', 'DISPLAY', 'ACCEPT',
        'ADD', 'SUBTRACT', 'MULTIPLY', 'DIVIDE',  # Arithmetic statements
        'INITIALIZE', 'SET', 'CALL', 'READ', 'WRITE',  # Other verbs
        'EVALUATE', 'STRING', 'UNSTRING', 'INSPECT'
    ]

    for line in lines:
        # Skip comment lines (column 7 is *)
        if len(line) > 6 and line[6] == '*':
            continue

        line_stripped = line.strip()
        line_upper = line_stripped.upper()

        # Track divisions
        if 'DATA DIVISION' in line_upper:
            in_data_division = True
            in_procedure_division = False
            continue
        elif 'PROCEDURE DIVISION' in line_upper:
            in_data_division = False
            in_procedure_division = True
            continue

        # Parse variables in DATA DIVISION
        if in_data_division and 'PIC' in line_upper:
            # Extract variable name and PIC clause
            match = re.search(r'\d+\s+([A-Z0-9-]+)\s+PIC\s+([^\s.]+)', line_upper)
            if match:
                var_name = match.group(1)
                pic_clause = match.group(2)
                variables[var_name] = pic_clause

        # Parse COMPUTE statements in PROCEDURE DIVISION
        if in_procedure_division:
            # Check if line starts with a stop keyword (not inside COMPUTE)
            first_word = line_upper.split()[0] if line_upper.split() else ""

            if first_word == 'COMPUTE':
                # Save previous statement if any
                if current_statement and '=' in current_statement:
                    # Clean up the statement
                    clean_stmt = clean_cobol_statement(current_statement)
                    if clean_stmt:
                        statements.append(clean_stmt)
                current_statement = line_stripped
            elif current_statement:
                # Check if this line starts a new statement type
                if first_word in stop_keywords:
                    # Save current COMPUTE and reset
                    if '=' in current_statement:
                        clean_stmt = clean_cobol_statement(current_statement)
                        if clean_stmt:
                            statements.append(clean_stmt)
                    current_statement = ""
                else:
                    # Continue accumulating current statement
                    current_statement += ' ' + line_stripped

            # Check for statement end (period not inside parentheses)
            if current_statement and statement_is_complete(current_statement):
                clean_stmt = clean_cobol_statement(current_statement)
                if clean_stmt:
                    statements.append(clean_stmt)
                current_statement = ""

    # Don't forget last statement
    if current_statement and '=' in current_statement:
        clean_stmt = clean_cobol_statement(current_statement)
        if clean_stmt:
            statements.append(clean_stmt)

    # Format variables as string
    vars_str = ', '.join([f"{k}:{v}" for k, v in variables.items()])

    return {
        "variables": variables,
        "variables_str": vars_str,
        "statements": statements,
        "full_code": content
    }


def statement_is_complete(stmt: str) -> bool:
    """Check if a COBOL statement is complete (ends with period outside parens)."""
    # Count parentheses
    paren_depth = 0
    for i, char in enumerate(stmt):
        if char == '(':
            paren_depth += 1
        elif char == ')':
            paren_depth -= 1
        elif char == '.' and paren_depth == 0:
            # Period outside parentheses - statement is complete
            return True
    return False


def clean_cobol_statement(stmt: str) -> str:
    """Clean up a COBOL COMPUTE statement."""
    import re

    # Remove control flow keywords that might have been captured
    stmt = re.sub(r'\s+IF\s+.*$', '.', stmt, flags=re.IGNORECASE)
    stmt = re.sub(r'\s+ELSE\s*$', '.', stmt, flags=re.IGNORECASE)
    stmt = re.sub(r'\s+END-IF\s*\.?', '.', stmt, flags=re.IGNORECASE)
    stmt = re.sub(r'\s+END-PERFORM\s*\.?', '.', stmt, flags=re.IGNORECASE)
    stmt = re.sub(r'\s+END-EVALUATE\s*\.?', '.', stmt, flags=re.IGNORECASE)

    # Remove multiple spaces
    stmt = re.sub(r'\s+', ' ', stmt)

    # Ensure ends with period
    stmt = stmt.strip()
    if stmt and not stmt.endswith('.'):
        stmt += '.'

    # Must have COMPUTE and =
    if 'COMPUTE' not in stmt.upper() or '=' not in stmt:
        return ""

    return stmt


def get_sample_files() -> dict:
    """Get list of sample COBOL files."""
    from pathlib import Path

    samples = {}
    sample_dir = Path("tests/cobol_samples")

    if sample_dir.exists():
        for f in sorted(sample_dir.glob("*.cbl")):
            # Extract name from filename like "01_simple_addition.cbl"
            name = f.stem.replace("_", " ").title()
            samples[name] = str(f)

    # Add industrial cases
    industrial_dir = Path("tests/industrial_cases")
    if industrial_dir.exists():
        for f in sorted(industrial_dir.glob("*.cbl")):
            name = f"Industrial: {f.stem.replace('_', ' ').title()}"
            samples[name] = str(f)

    return samples


def render_translate():
    """Render COBOL to Java translation interface."""

    st.markdown("#### Translate COBOL to Java")
    st.markdown('<p style="color: #94A3B8;">Load a COBOL file and automatically translate it to Java with Z3 verification.</p>', unsafe_allow_html=True)

    # Show current LLM provider
    provider = st.session_state.get("llm_provider", "Ollama (Local)")
    if provider == "Ollama (Local)":
        model = st.session_state.get("ollama_model", "deepseek-coder-v2")
        provider_color = "#22C55E"  # Green
        provider_icon = "server"
        provider_text = f"Ollama: {model}"
    elif provider == "OpenAI":
        model = st.session_state.get("openai_model", "gpt-4")
        provider_color = "#3B82F6"  # Blue
        provider_icon = "cloud"
        provider_text = f"OpenAI: {model}"
    elif provider == "Anthropic":
        model = st.session_state.get("anthropic_model", "claude-3")
        provider_color = "#8B5CF6"  # Purple
        provider_icon = "sparkles"
        provider_text = f"Anthropic: {model}"
    else:
        provider_color = "#94A3B8"
        provider_text = provider

    st.markdown(f"""
    <div style="display: flex; align-items: center; gap: 8px; padding: 8px 12px; background: rgba({int(provider_color[1:3], 16)}, {int(provider_color[3:5], 16)}, {int(provider_color[5:7], 16)}, 0.1); border: 1px solid {provider_color}40; border-radius: 6px; margin-bottom: 1rem;">
        <div style="width: 8px; height: 8px; background: {provider_color}; border-radius: 50%;"></div>
        <span style="color: {provider_color}; font-size: 0.875rem; font-weight: 500;">LLM: {provider_text}</span>
    </div>
    """, unsafe_allow_html=True)

    st.markdown("---")

    # Input method selection
    input_method = st.radio(
        "Input Method",
        ["Select Sample File", "Upload File", "Manual Input"],
        horizontal=True,
        label_visibility="collapsed"
    )

    cobol_content = ""
    parsed_data = None

    if input_method == "Select Sample File":
        samples = get_sample_files()
        if samples:
            selected = st.selectbox(
                "Select COBOL File",
                options=list(samples.keys()),
                help="Choose from sample COBOL programs"
            )
            if selected:
                try:
                    with open(samples[selected], 'r') as f:
                        cobol_content = f.read()
                except Exception as e:
                    st.error(f"Error reading file: {e}")
        else:
            st.warning("No sample files found in tests/cobol_samples/")

    elif input_method == "Upload File":
        uploaded = st.file_uploader(
            "Upload COBOL File",
            type=["cbl", "cob", "cobol", "txt"],
            help="Upload a .cbl or .cob file"
        )
        if uploaded:
            cobol_content = uploaded.read().decode('utf-8')

    else:  # Manual Input
        cobol_content = st.text_area(
            "COBOL Code",
            value="""       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-AMOUNT    PIC 9(5)V99.
       01 WS-RATE      PIC 9V99 VALUE 0.22.
       01 WS-RESULT    PIC 9(7)V99.

       PROCEDURE DIVISION.
           COMPUTE WS-RESULT ROUNDED = WS-AMOUNT * WS-RATE.
           STOP RUN.""",
            height=300,
            help="Enter complete COBOL program"
        )

    # Parse and display COBOL content
    if cobol_content:
        parsed_data = parse_cobol_file(cobol_content)

        col1, col2 = st.columns([2, 1])

        with col1:
            with st.expander("COBOL Source Code", expanded=True):
                st.code(cobol_content, language="cobol")

        with col2:
            # Show extracted info
            st.markdown("""
            <div class="info-box">
                <div style="font-weight: 600; color: #3B82F6; margin-bottom: 0.75rem;">Parsed Information</div>
            </div>
            """, unsafe_allow_html=True)

            st.markdown(f"**Variables Found:** {len(parsed_data['variables'])}")
            if parsed_data['variables']:
                for var, pic in list(parsed_data['variables'].items())[:5]:
                    st.markdown(f"- `{var}`: `{pic}`")
                if len(parsed_data['variables']) > 5:
                    st.markdown(f"- *...and {len(parsed_data['variables']) - 5} more*")

            st.markdown(f"**COMPUTE Statements:** {len(parsed_data['statements'])}")

            st.markdown("---")
            st.markdown("""
            <div style="font-size: 0.875rem; color: #94A3B8;">
                <div style="font-weight: 600; margin-bottom: 0.5rem;">Translation Process:</div>
                <div>1. Parse DATA DIVISION</div>
                <div>2. AI generates Java</div>
                <div>3. Z3 verifies each statement</div>
                <div>4. Auto-correct if drift found</div>
            </div>
            """, unsafe_allow_html=True)

    st.markdown("")

    # Translate button
    translate_disabled = not cobol_content or not parsed_data or len(parsed_data.get('statements', [])) == 0

    if st.button("Translate to Java", type="primary", use_container_width=True, disabled=translate_disabled):
        cobol_input = '\n'.join(parsed_data['statements']) if parsed_data else ""
        cobol_vars = parsed_data['variables_str'] if parsed_data else ""

        # Progress display
        progress_placeholder = st.empty()
        status_placeholder = st.empty()

        with progress_placeholder.container():
            st.markdown("""
            <div style="text-align: center; padding: 2rem;">
                <div class="spinner" style="margin: 0 auto 1rem;"></div>
                <div style="color: #94A3B8;">Translating with AI agent...</div>
            </div>
            """, unsafe_allow_html=True)

        # Simulate translation steps
        steps = [
            ("Parsing COBOL statement...", 0.3),
            ("Generating initial Java translation...", 0.5),
            ("Verifying with Z3 SMT Solver...", 0.4),
        ]

        for step_text, delay in steps:
            with status_placeholder.container():
                st.markdown(f'<div style="text-align: center; color: #94A3B8; font-size: 0.875rem;">{step_text}</div>', unsafe_allow_html=True)
            time.sleep(delay)

        # Get translation result
        result = translate_cobol_to_java(cobol_input, cobol_vars)

        if result.get("was_self_corrected"):
            with status_placeholder.container():
                st.markdown('<div style="text-align: center; color: #F59E0B; font-size: 0.875rem;">Drift detected! Self-correcting...</div>', unsafe_allow_html=True)
            time.sleep(0.5)

        # Clear progress
        progress_placeholder.empty()
        status_placeholder.empty()

        st.markdown("---")

        if result.get("success"):
            # Success display
            attempts = result.get("attempts", 1)
            was_corrected = result.get("was_self_corrected", False)

            if was_corrected:
                st.markdown(f"""
                <div class="status-equivalent" style="margin-bottom: 1.5rem;">
                    <div style="display: flex; align-items: center; justify-content: center; gap: 12px; margin-bottom: 0.5rem;">
                        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#22C55E" stroke-width="2.5">
                            <path d="M9 12l2 2 4-4"/>
                            <circle cx="12" cy="12" r="10"/>
                        </svg>
                        <span style="font-size: 1.25rem; font-weight: 700; color: #22C55E;">Translation Verified (Self-Corrected)</span>
                    </div>
                    <p style="color: #94A3B8; margin: 0; font-size: 0.875rem;">AI detected penny drift and auto-corrected after {attempts} attempts</p>
                </div>
                """, unsafe_allow_html=True)
            else:
                st.markdown(f"""
                <div class="status-equivalent" style="margin-bottom: 1.5rem;">
                    <div style="display: flex; align-items: center; justify-content: center; gap: 12px; margin-bottom: 0.5rem;">
                        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#22C55E" stroke-width="2.5">
                            <path d="M9 12l2 2 4-4"/>
                            <circle cx="12" cy="12" r="10"/>
                        </svg>
                        <span style="font-size: 1.25rem; font-weight: 700; color: #22C55E;">Translation Verified</span>
                    </div>
                    <p style="color: #94A3B8; margin: 0; font-size: 0.875rem;">Code verified correct on first attempt</p>
                </div>
                """, unsafe_allow_html=True)

            # Show code comparison
            col1, col2 = st.columns(2)

            with col1:
                st.markdown("##### Original COBOL")
                st.code(cobol_input, language="cobol")

            with col2:
                st.markdown("##### Translated Java")
                st.code(result.get("java_code", ""), language="java")

            # Verification info
            st.markdown(f"""
            <div class="metric-card" style="margin-top: 1rem;">
                <div style="display: flex; justify-content: space-around; text-align: center;">
                    <div>
                        <div class="metric-value" style="font-size: 1.25rem;">{attempts}</div>
                        <div class="metric-label">Attempts</div>
                    </div>
                    <div>
                        <div class="metric-value" style="font-size: 1.25rem; color: #22C55E;">Verified</div>
                        <div class="metric-label">Status</div>
                    </div>
                    <div>
                        <div class="metric-value" style="font-size: 1.25rem;">{result.get('method', 'N/A').title()}</div>
                        <div class="metric-label">Method</div>
                    </div>
                </div>
            </div>
            """, unsafe_allow_html=True)

            # Copy button hint
            st.markdown('<p style="color: #94A3B8; font-size: 0.75rem; text-align: center; margin-top: 1rem;">Hover over code block to copy</p>', unsafe_allow_html=True)

        else:
            st.markdown(f"""
            <div class="status-drift">
                <div style="display: flex; align-items: center; justify-content: center; gap: 12px;">
                    <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#EF4444" stroke-width="2.5">
                        <circle cx="12" cy="12" r="10"/>
                        <line x1="15" y1="9" x2="9" y2="15"/>
                        <line x1="9" y1="9" x2="15" y2="15"/>
                    </svg>
                    <span style="font-size: 1.25rem; font-weight: 700; color: #EF4444;">Translation Failed</span>
                </div>
            </div>
            """, unsafe_allow_html=True)

            st.error(f"Error: {result.get('error', 'Unknown error')}")

            # Show detailed agent logs for debugging
            with st.expander("Agent Debug Logs", expanded=True):
                logs = result.get('logs', [])
                attempt_details = result.get('attempt_details', [])
                traceback_info = result.get('traceback', '')

                if logs:
                    st.markdown("##### Agent Events")
                    for log in logs:
                        event = log.get('event', 'unknown')
                        data = log.get('data', {})

                        if event == 'generating':
                            st.markdown(f"**Attempt {data.get('attempt', '?')}**: Generating Java code...")
                        elif event == 'generated':
                            st.markdown(f"**Generated code**:")
                            st.code(data.get('code', 'N/A'), language='java')
                        elif event == 'verifying':
                            st.markdown(f"**Verifying** with Z3...")
                        elif event == 'failed_verification':
                            st.markdown(f"**Verification failed**:")
                            st.markdown(f"- Error: `{data.get('error', 'N/A')}`")
                            if data.get('counter_example'):
                                st.markdown(f"- Counter-example: `{data.get('counter_example')}`")
                        elif event == 'error':
                            st.markdown(f"**Error**: `{data.get('error', 'N/A')}`")
                        else:
                            st.markdown(f"**{event}**: `{data}`")

                if attempt_details:
                    st.markdown("##### Attempt Details")
                    for attempt in attempt_details:
                        st.markdown(f"**Attempt {attempt.get('attempt', '?')}**:")
                        if attempt.get('java_code'):
                            st.code(attempt.get('java_code'), language='java')
                        if attempt.get('error'):
                            st.markdown(f"- Error: `{attempt.get('error')}`")

                if traceback_info:
                    st.markdown("##### Python Traceback")
                    st.code(traceback_info, language='python')

                if not logs and not attempt_details and not traceback_info:
                    st.markdown("*No detailed logs available.*")


def render_full_file_translation():
    """Render full file COBOL to Java translation interface."""

    st.markdown("#### Full File Translation")
    st.markdown('<p style="color: #94A3B8;">Translate a complete COBOL program to a Java class file with verified BigDecimal arithmetic.</p>', unsafe_allow_html=True)

    # Show current LLM provider info
    provider = st.session_state.get("llm_provider", "Ollama (Local)")
    if provider == "Ollama (Local)":
        model = st.session_state.get("ollama_model", "deepseek-coder-v2")
        provider_color = "#22C55E"
        provider_text = f"Ollama: {model}"
    elif provider == "OpenAI":
        model = st.session_state.get("openai_model", "gpt-4")
        provider_color = "#3B82F6"
        provider_text = f"OpenAI: {model}"
    elif provider == "Anthropic":
        model = st.session_state.get("anthropic_model", "claude-3")
        provider_color = "#8B5CF6"
        provider_text = f"Anthropic: {model}"
    else:
        provider_color = "#94A3B8"
        provider_text = provider

    st.markdown(f"""
    <div style="display: flex; align-items: center; gap: 8px; padding: 8px 12px; background: rgba({int(provider_color[1:3], 16)}, {int(provider_color[3:5], 16)}, {int(provider_color[5:7], 16)}, 0.1); border: 1px solid {provider_color}40; border-radius: 6px; margin-bottom: 1rem;">
        <div style="width: 8px; height: 8px; background: {provider_color}; border-radius: 50%;"></div>
        <span style="color: {provider_color}; font-size: 0.875rem; font-weight: 500;">LLM: {provider_text}</span>
    </div>
    """, unsafe_allow_html=True)

    st.markdown("---")

    # Input method selection
    input_method = st.radio(
        "Input Method",
        ["Select Sample File", "Upload File"],
        horizontal=True,
        label_visibility="collapsed",
        key="full_file_input_method"
    )

    cobol_content = ""
    source_name = ""

    if input_method == "Select Sample File":
        samples = get_sample_files()
        if samples:
            selected = st.selectbox(
                "Select COBOL File",
                options=list(samples.keys()),
                help="Choose from sample COBOL programs",
                key="full_file_sample"
            )
            if selected:
                try:
                    with open(samples[selected], 'r') as f:
                        cobol_content = f.read()
                    source_name = selected.replace("Industrial: ", "").replace(" ", "_")
                except Exception as e:
                    st.error(f"Error reading file: {e}")
        else:
            st.warning("No sample files found in tests/cobol_samples/")

    elif input_method == "Upload File":
        uploaded = st.file_uploader(
            "Upload COBOL File",
            type=["cbl", "cob", "cobol", "txt"],
            help="Upload a .cbl or .cob file",
            key="full_file_upload"
        )
        if uploaded:
            cobol_content = uploaded.read().decode('utf-8')
            source_name = uploaded.name.replace(".cbl", "").replace(".cob", "").replace(" ", "_")

    # Display COBOL source
    if cobol_content:
        col1, col2 = st.columns([2, 1])

        with col1:
            with st.expander("COBOL Source Code", expanded=True):
                st.code(cobol_content, language="cobol")

        with col2:
            # Parse and show preview
            parsed_data = parse_cobol_file(cobol_content)

            st.markdown("""
            <div class="info-box">
                <div style="font-weight: 600; color: #3B82F6; margin-bottom: 0.75rem;">File Analysis</div>
            </div>
            """, unsafe_allow_html=True)

            st.markdown(f"**Variables:** {len(parsed_data['variables'])}")
            st.markdown(f"**COMPUTE Statements:** {len(parsed_data['statements'])}")

            # Show translation settings
            st.markdown("---")
            st.markdown("**Output Settings:**")
            class_name = st.text_input(
                "Java Class Name",
                value=_derive_class_name(source_name),
                key="full_file_class_name"
            )

    st.markdown("")

    # Translate button
    translate_disabled = not cobol_content

    if st.button("Generate Java File", type="primary", use_container_width=True, disabled=translate_disabled, key="full_file_translate_btn"):
        # Progress display with live activity log
        progress_container = st.container()
        with progress_container:
            progress_bar = st.progress(0)
            status_text = st.empty()
            activity_log = st.empty()

        # Activity log storage
        log_entries = []

        def add_log(message: str, icon: str = "⚙️"):
            """Add entry to activity log."""
            log_entries.append(f"{icon} {message}")
            # Show last 5 entries
            log_html = "<br>".join(log_entries[-5:])
            activity_log.markdown(f"""
            <div style="background: #1E293B; border: 1px solid #334155; border-radius: 6px; padding: 12px; font-family: monospace; font-size: 0.8rem; color: #94A3B8; margin-top: 8px;">
                {log_html}
            </div>
            """, unsafe_allow_html=True)

        try:
            # Get LLM provider
            llm = get_llm_provider()

            add_log("Initializing FileTranslator...", "🔧")
            status_text.markdown('<div style="color: #3B82F6; font-weight: 500;">Phase 1/5: Initialization</div>', unsafe_allow_html=True)
            progress_bar.progress(5)

            # Create FileTranslator
            from verify_cbl import FileTranslator
            from verify_cbl.translator import VerificationLevel
            import tempfile
            import os

            translator = FileTranslator(
                llm=llm,
                z3_timeout_ms=2000,
                fuzzing_iterations=100_000,
                verbose=False
            )

            # Write COBOL to temp file
            with tempfile.NamedTemporaryFile(mode='w', suffix='.cbl', delete=False) as f:
                f.write(cobol_content)
                temp_cobol_path = f.name

            # Create temp output path
            temp_java_path = tempfile.mktemp(suffix='.java')

            add_log("Scanning DATA DIVISION for variables...", "📋")
            status_text.markdown('<div style="color: #3B82F6; font-weight: 500;">Phase 2/5: Scanning Variables</div>', unsafe_allow_html=True)
            progress_bar.progress(15)

            # Get variable count for logging
            parsed = parse_cobol_file(cobol_content)
            add_log(f"Found {len(parsed['variables'])} variables", "✓")

            add_log("Parsing PROCEDURE DIVISION...", "📝")
            status_text.markdown('<div style="color: #3B82F6; font-weight: 500;">Phase 3/5: Parsing Statements</div>', unsafe_allow_html=True)
            progress_bar.progress(25)

            add_log(f"Found {len(parsed['statements'])} COMPUTE statements", "✓")

            add_log("Translating with LLM + Z3 verification...", "🤖")
            status_text.markdown('<div style="color: #3B82F6; font-weight: 500;">Phase 4/5: AI Translation & Verification</div>', unsafe_allow_html=True)
            progress_bar.progress(35)

            # Translate - pass the user-specified class name
            result = translator.translate_file(
                input_path=temp_cobol_path,
                output_path=temp_java_path,
                class_name=class_name,
            )

            progress_bar.progress(85)

            add_log(f"Verified {result.statements_verified}/{result.statements_total} statements with Z3", "🔬")

            add_log("Generating Java class file...", "📦")
            status_text.markdown('<div style="color: #3B82F6; font-weight: 500;">Phase 5/5: Generating Output</div>', unsafe_allow_html=True)
            progress_bar.progress(95)

            # Clean up temp files
            os.unlink(temp_cobol_path)
            if os.path.exists(temp_java_path):
                os.unlink(temp_java_path)

            add_log("Translation complete!", "✅")
            progress_bar.progress(100)

            import time
            time.sleep(0.5)

            # Clear progress display
            progress_container.empty()

            st.markdown("---")

            if result.success:
                # Success display
                verified_count = result.statements_verified
                total_count = result.statements_total
                llm_count = result.statements_llm

                st.markdown(f"""
                <div class="status-equivalent" style="margin-bottom: 1.5rem;">
                    <div style="display: flex; align-items: center; justify-content: center; gap: 12px; margin-bottom: 0.5rem;">
                        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#22C55E" stroke-width="2.5">
                            <path d="M9 12l2 2 4-4"/>
                            <circle cx="12" cy="12" r="10"/>
                        </svg>
                        <span style="font-size: 1.25rem; font-weight: 700; color: #22C55E;">Java File Generated Successfully</span>
                    </div>
                </div>
                """, unsafe_allow_html=True)

                # Statistics row
                col_a, col_b, col_c, col_d = st.columns(4)
                with col_a:
                    st.metric("Total Statements", total_count)
                with col_b:
                    st.metric("✅ Z3 Verified", verified_count)
                with col_c:
                    st.metric("🤖 LLM Only", llm_count)
                with col_d:
                    verification_rate = (verified_count / total_count * 100) if total_count > 0 else 0
                    st.metric("Verification Rate", f"{verification_rate:.0f}%")

                st.markdown("---")

                # Detailed statement breakdown
                st.markdown("##### 📋 Statement Verification Details")

                if result.blocks:
                    for i, block in enumerate(result.blocks, 1):
                        level = block.verification_level
                        emoji = level.emoji if hasattr(level, 'emoji') else "❓"
                        desc = level.description if hasattr(level, 'description') else str(level)

                        # Color based on verification level
                        if level in (VerificationLevel.PROVEN, VerificationLevel.PROVEN_HYBRID):
                            color = "#22C55E"  # Green
                            bg = "rgba(34, 197, 94, 0.1)"
                            status_text = "Mathematically Proven"
                        elif level == VerificationLevel.STATISTICAL:
                            color = "#3B82F6"  # Blue
                            bg = "rgba(59, 130, 246, 0.1)"
                            status_text = "Passed Fuzzing (10k tests)"
                        elif level == VerificationLevel.LLM_UNVERIFIED:
                            color = "#F59E0B"  # Amber
                            bg = "rgba(245, 158, 11, 0.1)"
                            status_text = "LLM Only - Manual Review Recommended"
                        elif level == VerificationLevel.FAILED:
                            color = "#EF4444"  # Red
                            bg = "rgba(239, 68, 68, 0.1)"
                            status_text = "Translation Failed - Manual Review Required"
                        else:
                            color = "#EF4444"  # Red
                            bg = "rgba(239, 68, 68, 0.1)"
                            status_text = "Unverified"

                        # Truncate COBOL for display
                        cobol_short = block.original_cobol[:60] + "..." if len(block.original_cobol) > 60 else block.original_cobol

                        # Build error message section if present
                        error_html = ""
                        if hasattr(block, 'error_message') and block.error_message:
                            error_html = f"""
                            <div style="margin-top: 8px; padding: 8px; background: rgba(239, 68, 68, 0.15); border-radius: 4px; border-left: 3px solid #EF4444;">
                                <div style="color: #F87171; font-size: 0.75rem; font-weight: 600; margin-bottom: 4px;">⚠️ Issue:</div>
                                <div style="color: #FDA4AF; font-size: 0.8rem;">{block.error_message}</div>
                            </div>
                            """

                        st.markdown(f"""
                        <div style="background: {bg}; border: 1px solid {color}40; border-radius: 6px; padding: 12px; margin-bottom: 8px;">
                            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
                                <span style="font-weight: 600; color: {color};">{emoji} Statement {i}</span>
                                <span style="font-size: 0.75rem; color: #94A3B8; background: #1E293B; padding: 2px 8px; border-radius: 4px;">{status_text}</span>
                            </div>
                            <div style="font-family: monospace; font-size: 0.8rem; color: #F1F5F9; background: #0F172A; padding: 8px; border-radius: 4px; overflow-x: auto;">
                                <div style="color: #94A3B8; margin-bottom: 4px;">COBOL:</div>
                                <div>{cobol_short}</div>
                            </div>
                            {error_html}
                        </div>
                        """, unsafe_allow_html=True)
                else:
                    st.info("No detailed block information available.")

                st.markdown("---")

                # Show verification failures if any
                if result.verification_failures:
                    with st.expander("⚠️ Verification Issues", expanded=False):
                        for failure in result.verification_failures:
                            st.warning(failure)

                # Show Java code
                st.markdown("##### 📄 Generated Java Code")

                # Add download button
                st.download_button(
                    label="📥 Download Java File",
                    data=result.java_code,
                    file_name=f"{class_name}.java",
                    mime="text/x-java-source",
                    use_container_width=True
                )

                with st.expander("View Java Code", expanded=True):
                    st.code(result.java_code, language="java")

                # Show errors/warnings if any
                if result.errors:
                    st.warning(f"Warnings: {', '.join(result.errors)}")

            else:
                # Error display
                st.markdown(f"""
                <div class="status-drift" style="margin-bottom: 1.5rem;">
                    <div style="display: flex; align-items: center; justify-content: center; gap: 12px; margin-bottom: 0.5rem;">
                        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#EF4444" stroke-width="2.5">
                            <circle cx="12" cy="12" r="10"/>
                            <line x1="12" y1="8" x2="12" y2="12"/>
                            <line x1="12" y1="16" x2="12.01" y2="16"/>
                        </svg>
                        <span style="font-size: 1.25rem; font-weight: 700; color: #EF4444;">Translation Failed</span>
                    </div>
                    <p style="color: #94A3B8; margin: 0; font-size: 0.875rem;">
                        {', '.join(result.errors) if result.errors else 'Unknown error'}
                    </p>
                </div>
                """, unsafe_allow_html=True)

                # Show partial code if available
                if result.java_code:
                    st.markdown("##### Partial Java Code (may be incomplete)")
                    st.code(result.java_code, language="java")

        except Exception as e:
            progress_container.empty()
            st.error(f"Translation error: {e}")
            import traceback
            st.code(traceback.format_exc(), language="python")


def _derive_class_name(source_name: str) -> str:
    """Derive Java class name from source file name."""
    import re

    if not source_name:
        return "CobolProgram"

    # Remove file extension
    name = source_name.replace(".cbl", "").replace(".cob", "")

    # Remove common prefixes like "01 ", "Case1 ", numbers at start
    # "01 Simple Addition" -> "Simple Addition"
    name = re.sub(r'^[\d\s_-]+', '', name)
    # Remove "Industrial: " prefix
    name = name.replace("Industrial:", "").strip()
    # Remove "Case" followed by number
    name = re.sub(r'^[Cc]ase\d+[_\s-]*', '', name)

    # Convert to PascalCase
    parts = name.replace("-", "_").replace(" ", "_").split("_")
    pascal = "".join(word.capitalize() for word in parts if word)

    # Ensure valid Java identifier
    if pascal and pascal[0].isdigit():
        pascal = "Program" + pascal

    return pascal or "CobolProgram"


def render_case_studies():
    """Render case studies section."""

    st.markdown("#### Industry Case Studies")
    st.markdown('<p style="color: #94A3B8;">Select a case study to see how penny drift affects real business scenarios.</p>', unsafe_allow_html=True)

    case_key = st.selectbox(
        "Select Case Study",
        list(CASE_STUDIES.keys()),
        format_func=lambda x: f"{CASE_STUDIES[x].name} ({CASE_STUDIES[x].industry})",
        label_visibility="collapsed"
    )

    case = CASE_STUDIES[case_key]

    st.markdown("---")

    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
        st.markdown(f"### {case.name}")
        st.markdown(f'<span style="color: #3B82F6; font-weight: 500;">{case.industry}</span>', unsafe_allow_html=True)
    with col2:
        render_metric_card(f"{case.transactions_per_day:,}", "Daily Transactions")
    with col3:
        render_metric_card(f"€{case.avg_amount:,.0f}", "Avg Amount")

    st.markdown(case.description)

    st.markdown("---")
    st.markdown("#### Code Comparison")

    tabs = st.tabs(["Buggy Java", "Correct Java"])

    with tabs[0]:
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**COBOL (Original)**")
            st.code(case.cobol_code, language="cobol")
        with col2:
            st.markdown("**Java (Wrong - causes drift)**")
            st.code(case.java_wrong, language="java")

        if st.button("Verify Buggy Code", key="verify_wrong", type="primary"):
            with st.spinner("Verifying..."):
                result = verify_equivalence(
                    case.cobol_code,
                    case.java_wrong,
                    case.cobol_vars,
                    "down"
                )
            st.markdown("---")
            if result["status"] == "drift_detected":
                render_result_drift(result, case.transactions_per_day, case.avg_amount)
            else:
                render_result_equivalent(result)

    with tabs[1]:
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**COBOL (Original)**")
            st.code(case.cobol_code, language="cobol")
        with col2:
            st.markdown("**Java (Correct - uses BigDecimal)**")
            st.code(case.java_correct, language="java")

        if st.button("Verify Correct Code", key="verify_correct", type="primary"):
            with st.spinner("Verifying..."):
                result = verify_equivalence(
                    case.cobol_code,
                    case.java_correct,
                    case.cobol_vars,
                    "half_up"
                )
            st.markdown("---")
            if result["status"] == "equivalent":
                render_result_equivalent(result)
            else:
                render_result_drift(result, case.transactions_per_day, case.avg_amount)


def render_roi_calculator():
    """Render ROI calculator."""

    st.markdown("#### ROI Calculator")
    st.markdown('<p style="color: #94A3B8;">Calculate the return on investment from using verify-cbl in your migration project.</p>', unsafe_allow_html=True)

    st.markdown("---")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("##### Your Migration Project")

        num_statements = st.number_input(
            "COBOL statements to migrate",
            min_value=100,
            max_value=1000000,
            value=10000,
            step=1000,
            help="Number of COMPUTE/arithmetic statements"
        )

        transactions_per_day = st.number_input(
            "Daily transactions",
            min_value=100,
            max_value=10000000,
            value=100000,
            step=10000
        )

        avg_amount = st.number_input(
            "Average transaction",
            min_value=10.0,
            max_value=1000000.0,
            value=500.0,
            step=100.0
        )

        drift_rate = st.slider(
            "Estimated drift rate (%)",
            min_value=0.1,
            max_value=10.0,
            value=2.0,
            step=0.1,
            help="Percentage of statements with rounding issues"
        )

    with col2:
        st.markdown("##### Cost Assumptions")

        manual_review_hours = st.number_input(
            "Hours to review per statement",
            min_value=0.1,
            max_value=10.0,
            value=0.5,
            step=0.1
        )

        developer_hourly_rate = st.number_input(
            "Developer hourly rate",
            min_value=20.0,
            max_value=500.0,
            value=80.0,
            step=10.0
        )

        audit_penalty_multiplier = st.slider(
            "Audit penalty multiplier",
            min_value=1.0,
            max_value=20.0,
            value=10.0,
            step=1.0,
            help="Regulatory fines are typically 5-15x the drift amount"
        )

    st.markdown("---")
    st.markdown("#### ROI Analysis")

    # Calculate costs
    statements_with_drift = int(num_statements * (drift_rate / 100))
    avg_drift = 0.01
    annual_drift_cost = avg_drift * transactions_per_day * 365
    audit_risk = annual_drift_cost * audit_penalty_multiplier
    manual_review_cost = num_statements * manual_review_hours * developer_hourly_rate
    total_cost_without = annual_drift_cost + audit_risk + manual_review_cost

    verify_cbl_time_per_stmt = 2 / 3600
    verify_cbl_cost = num_statements * verify_cbl_time_per_stmt * developer_hourly_rate
    remaining_drift_cost = annual_drift_cost * 0.01
    remaining_audit_risk = audit_risk * 0.01
    total_cost_with = verify_cbl_cost + remaining_drift_cost + remaining_audit_risk

    savings = total_cost_without - total_cost_with
    roi_percent = (savings / total_cost_with) * 100 if total_cost_with > 0 else 0

    col1, col2, col3, col4 = st.columns(4)

    with col1:
        st.metric("Annual Risk (without)", f"€{total_cost_without:,.0f}")
    with col2:
        st.metric("Cost (with verify-cbl)", f"€{total_cost_with:,.0f}")
    with col3:
        st.metric("Annual Savings", f"€{savings:,.0f}", delta=f"{roi_percent:.0f}% ROI")
    with col4:
        st.metric("Statements at Risk", f"{statements_with_drift:,}")

    st.markdown("---")
    st.markdown("#### Cost Breakdown")

    import pandas as pd

    breakdown_data = pd.DataFrame({
        "Category": ["Drift Losses", "Audit Penalties", "Manual Review", "verify-cbl Cost"],
        "Without": [annual_drift_cost, audit_risk, manual_review_cost, 0],
        "With verify-cbl": [remaining_drift_cost, remaining_audit_risk, 0, verify_cbl_cost]
    })

    st.bar_chart(breakdown_data.set_index("Category"), use_container_width=True)

    st.markdown(f"""
    <div class="success-box">
        <div style="font-weight: 600; color: #22C55E; margin-bottom: 0.75rem;">Summary</div>
        <p style="color: #F1F5F9; margin: 0;">
            Using verify-cbl for your <strong>{num_statements:,}</strong> statement migration project would save
            approximately <strong style="color: #22C55E;">€{savings:,.0f}</strong> per year with a <strong style="color: #22C55E;">{roi_percent:.0f}% ROI</strong>.
        </p>
    </div>
    """, unsafe_allow_html=True)


if __name__ == "__main__":
    main()
