"""
verify-cbl Demo - COBOL to Java Translation with Z3 Verification
Clean interface with detailed verification insights and ROI analysis.
"""

import streamlit as st
import sys
from pathlib import Path
from dataclasses import dataclass

# Add src to path
_src_path = Path(__file__).parent.parent / "src"
if _src_path.exists() and str(_src_path) not in sys.path:
    sys.path.insert(0, str(_src_path))

try:
    from verify_cbl import FileTranslator
    from verify_cbl.agent import OllamaLLM, OpenAILLM, AnthropicLLM
    VERIFY_CBL_AVAILABLE = True
except ImportError:
    VERIFY_CBL_AVAILABLE = False


# =============================================================================
# Examples
# =============================================================================

@dataclass
class Example:
    name: str
    path: str
    transactions_daily: int
    description: str


EXAMPLES = {
    "payroll": Example(
        "Payroll Calculation",
        "tests/industrial_cases/case1_payroll_complex.cbl",
        2500,
        "Gross/net pay with taxes, overtime, bonuses"
    ),
    "insurance": Example(
        "Insurance Premium",
        "tests/industrial_cases/case2_insurance_premium.cbl",
        15000,
        "Base premium with risk factors and interest"
    ),
    "loan": Example(
        "Loan Amortization",
        "tests/industrial_cases/case3_loan_amortization.cbl",
        25000,
        "French amortization with APR calculation"
    ),
    "chained": Example(
        "Chained Rounding",
        "tests/industrial_cases/case4_chained_rounding.cbl",
        100000,
        "Maximum penny drift scenario"
    ),
    "forex": Example(
        "Forex Settlement",
        "tests/industrial_cases/case5_forex_settlement.cbl",
        50000,
        "Multi-currency with spread and commissions"
    ),
}


# =============================================================================
# Page Setup
# =============================================================================

def setup_page():
    st.set_page_config(
        page_title="verify-cbl",
        page_icon="check",
        layout="wide",
        initial_sidebar_state="expanded"
    )

    # Minimal clean CSS
    st.markdown("""
    <style>
    /* Clean dark theme */
    .stApp { background-color: #0f172a; }

    /* Container */
    .block-container {
        padding: 1rem 2rem !important;
        max-width: 1400px;
    }

    /* Hide streamlit elements */
    #MainMenu, footer, header { visibility: hidden; }

    /* Code blocks */
    .stCodeBlock {
        border: 1px solid #334155;
        border-radius: 6px;
        max-height: 400px;
        overflow-y: auto;
    }

    /* Sidebar */
    [data-testid="stSidebar"] {
        background: #1e293b;
    }
    </style>
    """, unsafe_allow_html=True)


# =============================================================================
# Sidebar
# =============================================================================

def render_sidebar():
    with st.sidebar:
        st.markdown("### LLM Settings")

        provider = st.selectbox("Provider", ["Ollama", "OpenAI", "Anthropic"])
        st.session_state.llm_provider = provider

        if provider == "Ollama":
            st.session_state.ollama_model = st.selectbox(
                "Model",
                ["deepseek-coder-v2", "qwen2.5-coder:7b", "codellama:7b"]
            )
            st.session_state.ollama_url = st.text_input(
                "URL",
                "http://localhost:11434"
            )

        elif provider == "OpenAI":
            st.session_state.openai_key = st.text_input("API Key", type="password")
            st.session_state.openai_model = st.selectbox(
                "Model",
                ["gpt-4-turbo", "gpt-4", "gpt-3.5-turbo"]
            )

        else:
            st.session_state.anthropic_key = st.text_input("API Key", type="password")
            st.session_state.anthropic_model = st.selectbox(
                "Model",
                ["claude-3-5-sonnet-20241022", "claude-3-opus-20240229"]
            )

        st.markdown("---")
        st.markdown("### ROI Calculation")
        st.session_state.transactions_daily = st.number_input(
            "Daily Transactions",
            min_value=100,
            max_value=10_000_000,
            value=st.session_state.get("transactions_daily", 10000),
            step=1000
        )

        st.markdown("---")
        st.caption("[Documentation](https://github.com/alepot55/verify-cbl)")


def get_llm():
    if not VERIFY_CBL_AVAILABLE:
        return None
    provider = st.session_state.get("llm_provider", "Ollama")
    try:
        if provider == "Ollama":
            return OllamaLLM(
                model=f"ollama/{st.session_state.get('ollama_model', 'deepseek-coder-v2')}",
                api_base=st.session_state.get("ollama_url", "http://localhost:11434")
            )
        elif provider == "OpenAI":
            key = st.session_state.get("openai_key", "")
            if not key:
                return None
            return OpenAILLM(
                model=st.session_state.get("openai_model", "gpt-4-turbo"),
                api_key=key
            )
        else:
            key = st.session_state.get("anthropic_key", "")
            if not key:
                return None
            return AnthropicLLM(
                model=st.session_state.get("anthropic_model", "claude-3-5-sonnet-20241022"),
                api_key=key
            )
    except Exception:
        return None


# =============================================================================
# Translation
# =============================================================================

def do_translation(cobol_content: str):
    import tempfile
    import os

    llm = get_llm()
    if llm is None:
        st.error("Configure LLM in sidebar first")
        return None

    try:
        translator = FileTranslator(
            llm=llm,
            z3_timeout_ms=2000,
            fuzzing_iterations=100_000,
            verbose=False
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".cbl", delete=False) as f:
            f.write(cobol_content)
            temp_cbl = f.name

        temp_java = tempfile.mktemp(suffix=".java")
        source = st.session_state.get("source_name", "Program")
        class_name = "".join(
            w.capitalize() for w in source.replace("-", "_").split("_") if w
        ) or "Program"

        result = translator.translate_file(temp_cbl, temp_java, class_name=class_name)

        os.unlink(temp_cbl)
        if os.path.exists(temp_java):
            os.unlink(temp_java)

        return result

    except Exception as e:
        st.error(f"Translation error: {e}")
        return None


# =============================================================================
# Results Display
# =============================================================================

def render_verification_details(result):
    """Show detailed breakdown of how each statement was verified."""
    if not hasattr(result, 'blocks') or not result.blocks:
        return

    st.markdown("#### Verification Details")

    # Count by method
    z3_count = 0
    fuzzing_count = 0
    llm_count = 0
    error_count = 0

    for block in result.blocks:
        method = getattr(block, 'verification_method', 'unknown')
        if 'formal' in method or 'proven' in method.lower():
            z3_count += 1
        elif 'fuzzing' in method or 'hybrid' in method:
            fuzzing_count += 1
        elif 'error' in method:
            error_count += 1
        else:
            llm_count += 1

    # Show summary
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Z3 Proven", z3_count, help="Mathematically proven correct")
    col2.metric("Fuzzing Tested", fuzzing_count, help="Tested with 100K random inputs")
    col3.metric("LLM Only", llm_count, help="Not formally verified")
    col4.metric("Errors", error_count, help="Translation errors")

    # Show each statement
    with st.expander("View All Statements", expanded=False):
        for i, block in enumerate(result.blocks, 1):
            method = getattr(block, 'verification_method', 'unknown')
            cobol = getattr(block, 'original_cobol', '')[:70]
            passed = getattr(block, 'verification_passed', False)

            # Badge
            if 'formal' in method or 'proven' in method.lower():
                badge = ":green[Z3]"
            elif 'fuzzing' in method:
                badge = ":orange[FUZZ]"
            else:
                badge = ":blue[LLM]"

            status = ":white_check_mark:" if passed else ":x:"
            st.markdown(f"{i}. {badge} {status} `{cobol}...`")


def render_roi_analysis(result):
    """Show financial impact analysis with editable parameters."""
    st.markdown("#### Financial Impact Analysis")

    verified = result.statements_verified
    total = result.statements_total
    unverified = total - verified
    rate = (verified / total * 100) if total > 0 else 0

    # Editable parameters in visible columns
    st.markdown("**Parameters**")
    col1, col2, col3, col4 = st.columns(4)

    with col1:
        daily_tx = st.number_input(
            "Daily Transactions",
            min_value=100,
            max_value=10_000_000,
            value=st.session_state.get("transactions_daily", 10000),
            step=1000,
            key="roi_daily_tx"
        )

    with col2:
        avg_drift = st.number_input(
            "Avg Drift (€/error)",
            min_value=0.001,
            max_value=1.0,
            value=0.01,
            step=0.005,
            format="%.3f",
            key="roi_avg_drift"
        )

    with col3:
        error_prob = st.number_input(
            "Error Probability (%)",
            min_value=1,
            max_value=50,
            value=10,
            step=1,
            key="roi_error_prob"
        ) / 100  # Convert to decimal

    with col4:
        audit_multiplier = st.number_input(
            "Audit Multiplier",
            min_value=1,
            max_value=50,
            value=10,
            step=1,
            key="roi_audit_mult"
        )

    # Calculations
    working_days = 250
    annual_tx = daily_tx * working_days

    # Risk calculations
    potential_risk = total * error_prob * avg_drift * annual_tx
    actual_risk = unverified * error_prob * avg_drift * annual_tx
    risk_avoided = potential_risk - actual_risk
    audit_risk_avoided = risk_avoided * audit_multiplier
    total_value = risk_avoided + audit_risk_avoided

    st.markdown("---")

    # Results display
    st.markdown("**Results**")
    col1, col2, col3, col4 = st.columns(4)

    with col1:
        st.metric(
            "Verification Rate",
            f"{rate:.0f}%",
            f"{verified}/{total} statements"
        )

    with col2:
        st.metric(
            "Annual Transactions",
            f"{annual_tx:,}",
            f"{daily_tx:,}/day × {working_days} days"
        )

    with col3:
        st.metric(
            "Drift Risk Avoided",
            format_currency(risk_avoided),
            f"€{avg_drift:.3f} × {error_prob*100:.0f}% × {verified} stmts"
        )

    with col4:
        st.metric(
            "Audit Risk Avoided",
            format_currency(audit_risk_avoided),
            f"×{audit_multiplier} regulatory"
        )

    # Total value highlight
    st.success(f"**Total Annual Value: {format_currency(total_value)}**")

    # Calculation breakdown (collapsed for reference)
    with st.expander("Calculation Formula"):
        st.markdown(f"""
```
Risk per statement = error_prob × avg_drift × annual_transactions
                   = {error_prob:.0%} × €{avg_drift:.3f} × {annual_tx:,}
                   = €{error_prob * avg_drift * annual_tx:,.2f} per unverified statement

Potential risk (all unverified) = {total} × €{error_prob * avg_drift * annual_tx:,.2f} = {format_currency(potential_risk)}
Actual risk (remaining)         = {unverified} × €{error_prob * avg_drift * annual_tx:,.2f} = {format_currency(actual_risk)}
Drift risk avoided              = {format_currency(potential_risk)} - {format_currency(actual_risk)} = {format_currency(risk_avoided)}
Audit risk avoided              = {format_currency(risk_avoided)} × {audit_multiplier} = {format_currency(audit_risk_avoided)}
────────────────────────────────
Total annual value              = {format_currency(total_value)}
```
        """)


def format_currency(amount: float) -> str:
    if amount >= 1_000_000:
        return f"€{amount/1_000_000:.1f}M"
    elif amount >= 1_000:
        return f"€{amount/1_000:.1f}K"
    else:
        return f"€{amount:.0f}"


# =============================================================================
# Main App
# =============================================================================

def main():
    setup_page()
    render_sidebar()

    # Initialize
    if "java_result" not in st.session_state:
        st.session_state.java_result = None
        st.session_state.cobol_content = ""

    # Header
    st.markdown("## verify-cbl")
    st.caption("COBOL to Java Translation with Z3 Formal Verification")

    st.markdown("---")

    # Input row: upload, example, or paste
    col1, col2 = st.columns([1, 2])

    with col1:
        uploaded = st.file_uploader("Upload COBOL", type=["cbl", "cob"])
        if uploaded:
            st.session_state.cobol_content = uploaded.read().decode("utf-8")
            st.session_state.source_name = uploaded.name.replace(".cbl", "").replace(".cob", "")
            st.session_state.java_result = None

        example_key = st.selectbox(
            "Or select example",
            [""] + list(EXAMPLES.keys()),
            format_func=lambda k: "Choose..." if k == "" else f"{EXAMPLES[k].name}"
        )
        if example_key:
            ex = EXAMPLES[example_key]
            path = Path(ex.path)
            if path.exists():
                st.session_state.cobol_content = path.read_text()
                st.session_state.source_name = path.stem
                st.session_state.transactions_daily = ex.transactions_daily

    with col2:
        pasted = st.text_area(
            "Or paste COBOL code",
            height=180,
            placeholder="Paste your COBOL code here...",
            key="cobol_paste"
        )
        if pasted:
            st.session_state.cobol_content = pasted
            st.session_state.source_name = "CustomProgram"
            st.session_state.java_result = None

    # Translate button
    translate_btn = st.button(
        "Translate & Verify",
        type="primary",
        disabled=not st.session_state.cobol_content or not VERIFY_CBL_AVAILABLE
    )

    # Execute translation
    if translate_btn and st.session_state.cobol_content:
        with st.spinner("Translating and verifying with Z3..."):
            result = do_translation(st.session_state.cobol_content)
            if result:
                st.session_state.java_result = result

    st.markdown("---")

    # Results section
    if st.session_state.java_result:
        result = st.session_state.java_result

        if result.success:
            st.success(f"Translation successful - {result.statements_verified}/{result.statements_total} statements verified")

            # Verification details
            render_verification_details(result)

            st.markdown("")

            # ROI analysis
            render_roi_analysis(result)

            st.markdown("")

            # Download
            if result.java_code:
                st.download_button(
                    "Download Java File",
                    result.java_code,
                    f"{st.session_state.get('source_name', 'Program')}.java",
                    mime="text/x-java"
                )
        else:
            st.error(f"Translation failed: {', '.join(result.errors) if result.errors else 'Unknown error'}")

    st.markdown("---")

    # Code panels
    col_cobol, col_java = st.columns(2)

    with col_cobol:
        st.markdown("**COBOL Source**")
        if st.session_state.cobol_content:
            st.code(st.session_state.cobol_content, language="cobol", line_numbers=True)
        else:
            st.info("Upload a file or select an example")

    with col_java:
        st.markdown("**Java Output**")
        if st.session_state.java_result and st.session_state.java_result.java_code:
            st.code(st.session_state.java_result.java_code, language="java", line_numbers=True)
        else:
            st.info("Click 'Translate' to generate Java code")


if __name__ == "__main__":
    main()
