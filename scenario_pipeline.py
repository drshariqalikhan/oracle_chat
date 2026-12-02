import argparse
import importlib
import re
from pathlib import Path
from typing import Any, TypeVar
from pydantic import BaseModel, Field, model_validator
from llm import generate

T = TypeVar("T", bound=BaseModel)


# --- Default Pydantic Schema matching the exact 8-step order ---
class ValuationScenario(BaseModel):
    narration: str = Field(
        ...,
        description="Spoken TTS-ready script covering the justification, step-by-step valuation math, and technicals-informed probability in Dave's humorous trader voice.",
    )
    fair_value_per_share: float
    probability: int = Field(..., ge=0, le=100)


class ScenarioAnalysisOutput(BaseModel):
    step_1_market_narrative: str = Field(
        ..., description="Spoken TTS-ready narration summarizing the market narrative."
    )
    step_2_forward_guidance: str = Field(
        ..., description="Spoken TTS-ready narration covering management's forward guidance."
    )
    step_3_narrative_guidance_reconciliation: str = Field(
        ..., description="Spoken TTS-ready narration reconciling narrative vs. guidance and key segments."
    )
    step_4_base_case_valuation: ValuationScenario
    step_5_bear_case_valuation: ValuationScenario
    step_6_bull_case_valuation: ValuationScenario
    step_7_probabilities_and_technicals: str = Field(
        ..., description="Spoken TTS-ready narration explaining chart technicals and scenario probabilities."
    )
    step_8_final_summary: str = Field(
        ..., description="Spoken TTS-ready closing summary and final thesis."
    )

    @model_validator(mode="after")
    def validate_probabilities_sum_to_100(self) -> "ScenarioAnalysisOutput":
        total = (
            self.step_4_base_case_valuation.probability
            + self.step_5_bear_case_valuation.probability
            + self.step_6_bull_case_valuation.probability
        )
        if total != 100:
            raise ValueError(f"Scenario probabilities must sum to 100, got {total}")
        return self


# --- Helper to extract/override XML tags in the upstream Markdown ---
def extract_tag(content: str, tag: str, default: str = "") -> str:
    match = re.search(rf"<{tag}>(.*?)</{tag}>", content, flags=re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else default


def upsert_tag(content: str, tag: str, value: str) -> str:
    """Replaces an existing <tag>...</tag> block or appends it if missing."""
    replacement = f"<{tag}>\n{value}\n</{tag}>"
    pattern = rf"<{tag}>.*?</{tag}>"
    if re.search(pattern, content, flags=re.DOTALL | re.IGNORECASE):
        return re.sub(pattern, replacement, content, count=1, flags=re.DOTALL | re.IGNORECASE)
    return f"{content.strip()}\n\n{replacement}"


# --- Prompt Builder ---
def build_analysis_prompt(upstream_markdown: str, extra_args: dict[str, Any] | None = None) -> str:
    context_md = upstream_markdown.strip()

    if extra_args:
        for key, val in extra_args.items():
            context_md = upsert_tag(context_md, key, str(val))

    ticker = extract_tag(context_md, "ticker", default="the target company")

    return f"""The output from this module is a YouTube narration script that will go to a TTS (Text-to-Speech) module later in the pipeline. The narration script must have ALL the following sections in this EXACT order.

**Host Persona & TTS Style Guidelines:**
- Write the narration script in the voice of the host, **Dave**, for his YouTube show, *"Is the bottom in?"*, covering {ticker}.
- Dave is an experienced **stock market trader** who naturally uses trading jargon at times (e.g., support/resistance, bagholders, dead cat bounce, multiple expansion, price action, catching a falling knife).
- Dave is **humorous** and tries to slip **1 or 2 sharp, natural jokes** into the analysis where appropriate without derailing the math.
- **TTS-Ready Prose:** Because this goes straight to a Text-to-Speech engine, write every narrative field as natural, conversational spoken sentences. Do NOT use markdown formatting (no asterisks, bullet points, hashtags, or emojis) inside the narration text, and write numbers/tickers so they read smoothly aloud.

All upstream research data is provided below inside XML-delimited Markdown sections (`<ticker>`, `<news_headlines>`, `<news_urls>`, `<remake_script>`, `<transcript>`, `<revenue_breakdown>`, `<financial_data>`, and `<technical_analysis>`).

<upstream_data>
{context_md}
</upstream_data>

**Your task is to generate the narration following these 8 sections in this EXACT order:**

**Section 1: Synthesize the Market Narrative (`step_1_market_narrative`)**
Using `<news_headlines>`, `<news_urls>`, `<remake_script>`, and your general market knowledge, narrate the current market narrative surrounding {ticker}. Cover the key catalysts driving recent price action (positive or negative) and investors' main concerns or excitement, paying special attention to topics highlighted in `<news_urls>` and `<remake_script>`.

**Section 2: Extract Forward Guidance (`step_2_forward_guidance`)**
Review `<transcript>` from the latest earnings call and narrate management's official outlook, including key quotes or figures on future revenue, margins, product launches, or strategic shifts.

**Section 3: Reconcile Narrative with Guidance (`step_3_narrative_guidance_reconciliation`)**
Critically compare the market narrative (Section 1) with management's guidance (Section 2). Explain whether they align or contradict, and call out the specific revenue segments or geographies driving this dynamic using `<revenue_breakdown>`.

**Section 4: Formulate the Base Case Valuation (`step_4_base_case_valuation`)**
Formulate the most likely 'Base Case' scenario in Dave's voice:
- Justification: Tie your reasoning back to the narrative and guidance.
- Valuation: Walk the listener through a clear, step-by-step, bottoms-up valuation (e.g., P/E, P/S, or simple DCF) starting from known figures in `<financial_data>` to derive a fair value per share.

**Section 5: Formulate the Bear Case Valuation (`step_5_bear_case_valuation`)**
Conceptualize a plausible pessimistic scenario in Dave's voice:
- Justification: Explain the internal or external catalysts that could cause underperformance.
- Valuation: Walk through a corresponding step-by-step bottoms-up valuation using `<financial_data>`.

**Section 6: Formulate the Bull Case Valuation (`step_6_bull_case_valuation`)**
Conceptualize a plausible optimistic scenario in Dave's voice:
- Justification: Explain the catalysts that could push the stock past base case expectations.
- Valuation: Walk through a corresponding step-by-step bottoms-up valuation using `<financial_data>`.

**Section 7: Assign Probabilities Informed by Technicals (`step_7_probabilities_and_technicals`)**
Review `<technical_analysis>`. Based on both the fundamentals from the previous sections AND the chart technicals, narrate the logical probability assigned to the Base, Bear, and Bull cases and explain how the price action influenced your weighting. The sum of probabilities across the three scenarios MUST equal 100.

**Section 8: Write a Final Summary (`step_8_final_summary`)**
Deliver a punchy closing summary paragraph of your overall findings and Dave's final verdict on whether the bottom is in.

**Output Format:**
Your final output must be a single, valid JSON object following the schema provided, keeping all sections in the exact order above. Do not include any markdown or text outside of the JSON object."""


# --- Core Pipeline Execution Function ---
def run_pipeline_step(
    input_path: str | Path,
    output_path: str | Path,
    schema: type[T],
    prompt_args: dict[str, Any] | None = None,
) -> T:
    """
    1. Reads the XML+Markdown upstream .md/.txt file.
    2. Merges optional prompt_args overrides into the XML tags.
    3. Calls generate() with the provided Pydantic schema.
    4. Writes the pure JSON output to output_path.
    """
    upstream_markdown = Path(input_path).read_text(encoding="utf-8")

    prompt = build_analysis_prompt(
        upstream_markdown=upstream_markdown,
        extra_args=prompt_args,
    )

    result = generate(prompt, schema=schema)

    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")

    return result


def load_schema_from_path(dotted_path: str) -> type[BaseModel]:
    module_path, class_name = dotted_path.split(":")
    module = importlib.import_module(module_path)
    cls = getattr(module, class_name)
    if not (isinstance(cls, type) and issubclass(cls, BaseModel)):
        raise TypeError(f"{dotted_path} is not a valid Pydantic BaseModel subclass.")
    return cls


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run 8-step YouTube TTS script pipeline.")
    parser.add_argument("--input", required=True, help="Path to upstream .md or .txt file")
    parser.add_argument("--output", required=True, help="Path to output .json or .txt file")
    parser.add_argument(
        "--schema",
        default="scenario_pipeline:ScenarioAnalysisOutput",
        help="Dotted path to Pydantic model (e.g., my_schemas:CustomScriptSchema)",
    )
    parser.add_argument(
        "--arg",
        action="append",
        default=[],
        help="Optional tag overrides in key=value format (e.g., ticker=MRVL)",
    )

    args = parser.parse_args()
    dynamic_args = dict(item.split("=", 1) for item in args.arg if "=" in item)
    schema_cls = load_schema_from_path(args.schema)

    run_pipeline_step(
        input_path=args.input,
        output_path=args.output,
        schema=schema_cls,
        prompt_args=dynamic_args,
    )
