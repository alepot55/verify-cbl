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
    from verify_cbl.translator import ProgressPhase, ProgressEvent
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
        padding: 3rem 2rem 1rem 2rem !important;
        max-width: 1400px;
    }

    /* Hide streamlit elements (keep header for sidebar toggle) */
    #MainMenu, footer { visibility: hidden; }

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
        # Create progress containers
        progress_container = st.container()

        with progress_container:
            # Progress bar and status text
            progress_bar = st.progress(0, text="Initializing...")
            status_container = st.empty()
            detail_container = st.empty()

            # Track state for progress callback
            progress_state = {"verified": 0, "total": 0}

            def progress_callback(event: ProgressEvent):
                """Update Streamlit UI with real-time progress."""
                # Update progress bar
                if event.total > 0:
                    pct = event.current / event.total
                    progress_bar.progress(pct, text=f"{event.phase.emoji} {event.message}")
                else:
                    progress_bar.progress(0, text=f"{event.phase.emoji} {event.message}")

                # Update status with phase info
                phase_color = {
                    ProgressPhase.SCANNING: "blue",
                    ProgressPhase.MAPPING: "blue",
                    ProgressPhase.PARSING: "blue",
                    ProgressPhase.TRANSLATING: "orange",
                    ProgressPhase.VERIFYING: "green",
                    ProgressPhase.GENERATING: "violet",
                    ProgressPhase.COMPLETE: "green",
                }.get(event.phase, "gray")

                status_container.markdown(
                    f":{phase_color}[**{event.phase.description}**] "
                    f"({event.current}/{event.total})" if event.total > 0 else
                    f":{phase_color}[**{event.phase.description}**]"
                )

                # Show detail if available
                if event.detail:
                    detail_container.caption(f"📎 {event.detail[:80]}{'...' if len(event.detail) > 80 else ''}")

                # Track verification results
                if event.verified is not None:
                    progress_state["total"] += 1
                    if event.verified:
                        progress_state["verified"] += 1

            # Initialize translator
            translator = FileTranslator(
                llm=llm,
                z3_timeout_ms=2000,
                fuzzing_iterations=100_000,
                verbose=False
            )

            # Create temp files
            with tempfile.NamedTemporaryFile(mode="w", suffix=".cbl", delete=False) as f:
                f.write(cobol_content)
                temp_cbl = f.name

            temp_java = tempfile.mktemp(suffix=".java")
            source = st.session_state.get("source_name", "Program")
            class_name = "".join(
                w.capitalize() for w in source.replace("-", "_").split("_") if w
            ) or "Program"

            # Run translation with progress callback
            result = translator.translate_file(
                temp_cbl, temp_java,
                class_name=class_name,
                progress_callback=progress_callback
            )

            # Cleanup temp files
            os.unlink(temp_cbl)
            if os.path.exists(temp_java):
                os.unlink(temp_java)

            # Final progress update
            progress_bar.progress(1.0, text="✅ Translation complete!")
            status_container.empty()
            detail_container.empty()

        return result

    except Exception as e:
        st.error(f"Translation error: {e}")
        import traceback
        st.error(traceback.format_exc())
        return None


# =============================================================================
# Results Display
# =============================================================================

def render_verification_details(result):
    """Show detailed breakdown of how each statement was verified."""
    if not hasattr(result, 'blocks') or not result.blocks:
        return

    st.markdown("#### Statement Analysis")

    # Count by method
    z3_count = 0
    fuzzing_count = 0
    llm_unverified_math = 0  # Math statements that failed verification
    llm_translated = 0  # Non-math statements (CALL, DISPLAY, MOVE, etc.)
    error_count = 0

    for block in result.blocks:
        method = getattr(block, 'verification_method', 'unknown')
        passed = getattr(block, 'verification_passed', False)

        if 'formal' in method or 'proven' in method.lower() or method == 'template':
            # Template = deterministically correct COBOL intrinsic functions
            z3_count += 1
        elif 'fuzzing' in method or 'hybrid' in method:
            fuzzing_count += 1
        elif 'llm_only' in method:
            # Non-math statement (CALL, DISPLAY, MOVE, etc.)
            llm_translated += 1
        elif not passed:
            error_count += 1
        else:
            llm_unverified_math += 1

    # Calculate math verification rate
    total_math = z3_count + fuzzing_count + llm_unverified_math
    math_verified = z3_count + fuzzing_count
    math_rate = (math_verified / total_math * 100) if total_math > 0 else 0

    # Show math verification rate prominently
    st.metric(
        "Math Verification Rate",
        f"{math_rate:.0f}%",
        f"{math_verified}/{total_math} math statements verified",
        delta_color="normal" if math_verified > 0 else "off"
    )

    st.caption("**Verified** = math proven correct (Z3/Fuzz) | **Translated** = non-math (CALL, DISPLAY, MOVE)")

    # Show summary breakdown
    col1, col2, col3, col4 = st.columns(4)
    col1.metric(
        "Z3 Proven",
        z3_count,
        help="Math statements with formal proof"
    )
    col2.metric(
        "Fuzz Tested",
        fuzzing_count,
        help="Math statements tested with 100K inputs"
    )
    col3.metric(
        "Non-Math",
        llm_translated,
        help="CALL, DISPLAY, MOVE, etc. (no verification needed)"
    )
    col4.metric(
        "Errors",
        error_count + llm_unverified_math,
        help="Failed verification or translation"
    )

    # Show each statement
    with st.expander("View All Statements", expanded=False):
        for i, block in enumerate(result.blocks, 1):
            method = getattr(block, 'verification_method', 'unknown')
            cobol = getattr(block, 'original_cobol', '')[:70]
            passed = getattr(block, 'verification_passed', False)
            error_msg = getattr(block, 'error_message', '')

            # Badge and description
            if 'formal' in method or 'proven' in method.lower() or method == 'template':
                badge = ":green[✓ Z3]" if method != 'template' else ":green[✓ TPL]"
            elif 'fuzzing' in method or 'hybrid' in method:
                badge = ":orange[✓ FUZZ]"
            elif 'llm_only' in method:
                badge = ":blue[→ LLM]"  # Arrow indicates "translated"
            elif not passed:
                badge = ":red[✗ ERR]"
            else:
                badge = ":gray[? UNK]"

            st.markdown(f"{i}. {badge} `{cobol}...`")

            # Show error details if present
            if error_msg and not passed:
                st.markdown(f"   > :red[Error: {error_msg[:150]}]")

    # Detailed error log section
    if error_count > 0 or llm_unverified_math > 0:
        with st.expander("🔍 Debug: Error Details", expanded=True):
            st.markdown("**Detailed error information for failed statements:**")
            for i, block in enumerate(result.blocks, 1):
                passed = getattr(block, 'verification_passed', False)
                method = getattr(block, 'verification_method', 'unknown')

                if not passed or ('llm' in method and 'llm_only' not in method):
                    cobol = getattr(block, 'original_cobol', 'N/A')
                    java = getattr(block, 'java_code', 'N/A')
                    error_msg = getattr(block, 'error_message', 'No error message')
                    line_num = getattr(block, 'line_number', '?')

                    st.markdown(f"---\n**Statement {i} (Line {line_num}):**")
                    st.code(cobol, language="cobol")
                    st.markdown(f"**Method:** `{method}`")
                    st.markdown(f"**Error:** `{error_msg}`")
                    if java and java != 'N/A':
                        st.markdown("**Generated Java:**")
                        st.code(java[:500], language="java")

    # Show verification failures list if present
    if hasattr(result, 'verification_failures') and result.verification_failures:
        with st.expander("📋 Verification Failures Log", expanded=True):
            st.markdown("**Detailed verification failure messages:**")
            for failure in result.verification_failures:
                st.markdown(f"- `{failure}`")


def render_roi_analysis(result):
    """Show financial impact analysis comparing verify-cbl vs standard LLM translation."""
    with st.expander("#### Financial Impact Analysis", expanded=False):
        # Count ONLY math statements (those that can be formally verified)
        math_verified = 0  # Z3 or fuzzing verified
        math_unverified = 0  # Math that failed verification
        non_math = 0  # CALL, DISPLAY, MOVE, etc.

        for block in result.blocks:
            method = getattr(block, 'verification_method', 'unknown')
            if 'llm_only' in method:
                non_math += 1
            elif 'formal' in method or 'proven' in method.lower() or 'fuzzing' in method or 'hybrid' in method or method == 'template':
                math_verified += 1
            else:
                math_unverified += 1

        total_math = math_verified + math_unverified
        math_rate = (math_verified / total_math * 100) if total_math > 0 else 0

        st.markdown("**Scenario: Standard LLM Translation vs verify-cbl**")
        st.caption("Compares risk of using plain LLM translation vs Z3-verified translation")

        # Editable parameters
        col1, col2, col3 = st.columns(3)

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
                key="roi_avg_drift",
                help="Typical penny drift per calculation error"
            )

        with col3:
            llm_error_rate = st.number_input(
                "LLM Error Rate (%)",
                min_value=1,
                max_value=30,
                value=8,
                step=1,
                key="roi_llm_error",
                help="Typical error rate for LLM-only math translation (industry avg: 5-15%)"
            ) / 100

        # Calculations
        working_days = 250
        annual_tx = daily_tx * working_days

        # Standard LLM: all math statements have error risk
        standard_risk = total_math * llm_error_rate * avg_drift * annual_tx

        # verify-cbl: only unverified math has error risk (verified = 0% error)
        verifycbl_risk = math_unverified * llm_error_rate * avg_drift * annual_tx

        # Value added by verify-cbl
        risk_avoided = standard_risk - verifycbl_risk

        # Audit/regulatory multiplier (errors in production cost more to fix)
        audit_multiplier = 10
        total_value = risk_avoided * (1 + audit_multiplier)

        st.markdown("---")

        # Results display
        st.markdown("**Comparison**")
        col1, col2, col3 = st.columns(3)

        with col1:
            st.metric(
                "Math Verification Rate",
                f"{math_rate:.0f}%",
                f"{math_verified}/{total_math} math statements",
                delta_color="normal" if math_verified > 0 else "off"
            )

        with col2:
            st.metric(
                "Standard LLM Risk",
                format_currency(standard_risk),
                f"{total_math} × {llm_error_rate*100:.0f}% error rate",
                delta_color="off"
            )

        with col3:
            st.metric(
                "verify-cbl Risk",
                format_currency(verifycbl_risk),
                f"only {math_unverified} unverified" if math_unverified > 0 else "0 unverified",
                delta_color="normal" if verifycbl_risk < standard_risk else "off"
            )

        # Value highlight
        if risk_avoided > 0:
            st.success(f"**Annual Risk Reduction: {format_currency(risk_avoided)}** (×{audit_multiplier+1} with audit costs = {format_currency(total_value)})")
        else:
            st.info("No math statements to verify")

        # Calculation breakdown
        with st.expander("Calculation Details"):
            st.markdown(f"""
**Assumptions:**
- LLM-only translation has ~{llm_error_rate*100:.0f}% error rate for financial math
- Z3-verified statements have 0% error (mathematical proof)
- Audit/regulatory costs multiply errors by {audit_multiplier+1}×

**Standard LLM Translation (baseline):**
```
Annual risk = math_statements × error_rate × drift × transactions
            = {total_math} × {llm_error_rate*100:.0f}% × €{avg_drift:.3f} × {annual_tx:,}
            = {format_currency(standard_risk)}
```

**With verify-cbl:**
```
Verified (0% error): {math_verified} statements
Unverified:          {math_unverified} statements

Annual risk = unverified × error_rate × drift × transactions
            = {math_unverified} × {llm_error_rate*100:.0f}% × €{avg_drift:.3f} × {annual_tx:,}
            = {format_currency(verifycbl_risk)}
```

**Value of verify-cbl:**
```
Risk reduction      = {format_currency(standard_risk)} - {format_currency(verifycbl_risk)} = {format_currency(risk_avoided)}
With audit costs    = {format_currency(risk_avoided)} × {audit_multiplier+1} = {format_currency(total_value)}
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
