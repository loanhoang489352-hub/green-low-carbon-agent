# chinese-word-pro

`chinese-word-pro` is a reusable Codex skill for creating, repairing, formatting, and validating Chinese Word `.docx` files and for finalizing bilingual academic submission Word deliverables.

It is built for academic and formal Chinese documents where typography, encoding, tables, figures, and formula rendering matter, especially when the final deliverable must be safe for submission rather than just visually acceptable at first glance.

## What This Skill Does

This skill is the Word-structure and typography specialist.

It helps the user:

- produce Chinese Word files from UTF-8 content sources
- enforce Chinese and Latin font separation correctly
- normalize table layout and three-line tables
- repair formula and subscript display problems
- reduce figure clipping and layout breakage
- inspect XML for garbling
- protect citation fields during DOCX post-processing
- finalize paired Chinese and English submission-ready Word files with the same structural rules
- safely refine mature Chinese and English Word manuscripts without forcing a Markdown rebuild

## Best Use Cases

Use this skill when the task involves:

- Chinese thesis or dissertation output
- Chinese journal article Word formatting
- table-heavy academic Word files
- mixed Chinese and English body text
- formula, Greek-letter, or subscript corruption in Word
- final manuscript delivery that must preserve citation fields
- Word-only final polish after the manuscript structure, formulas, tables, figures, and citations are already stable

## Design Position

This skill is not the manuscript controller.

It should usually be used as the downstream Word-finishing layer after content has already been prepared elsewhere.

In a paper workflow:

- `management-empirical-writer` controls manuscript logic and delivery gates
- `chinese-word-pro` controls Word finalization, typography, and damage prevention

In early drafting, Word is usually generated from a UTF-8 or Markdown source. In late-stage Word-only refinement, the active Chinese and English `.docx` files become the working manuscripts and Markdown is treated as archival unless the user explicitly requests a full rebuild.

## Core Non-negotiables

- Chinese content must begin from UTF-8 source files.
- `run.font.name` alone is not sufficient; East Asian fonts must be set explicitly.
- Final DOCX delivery must be checked for garbling in OOXML.
- Temporary exports must not directly overwrite the user-facing final DOCX.
- If citation fields are part of the workflow, post-processing must not flatten or remove them.

## Default Formatting Intent

Unless the user specifies otherwise, this skill aims for:

- Chinese body: `宋体`
- English body: `Times New Roman`
- stable heading hierarchy
- left-aligned academic paragraphs by default
- academic table geometry
- three-line tables where appropriate
- safer inline formula display

It is especially suited to Chinese academic writing where Word output must look disciplined rather than flashy.

## Recommended Workflow

For Markdown-first drafting:

1. Edit the UTF-8 content source first.
2. Generate a temporary DOCX with the project-approved export chain.
3. If the document uses citation fields, verify they are present before post-processing.
4. Run DOCX post-processing for tables, figures, paragraphs, and formulas.
5. Re-check citation fields after post-processing.
6. Check `word/document.xml` for garbling markers.
7. Render to images when rendering is available.
8. Only then replace the final user-facing `.docx`.

For Word-only refinement:

1. Confirm the active Chinese and English Word files.
2. Create temporary DOCX working copies from the active Word files.
3. Run a pre-edit citation-field audit when the document is citation-managed.
4. Apply only targeted citation-field-safe edits.
5. Run a post-edit citation-field audit and compare field count and citekey count with the pre-edit baseline.
6. Audit the touched structures: formulas, figures, captions, tables, paragraphs, pagination, and citation fields.
7. Visually inspect or render the touched pages when available.
8. Mirror the Chinese/English Word pair so the two files remain translation-equivalent.
9. Replace the active Word files only after both language versions pass.
10. Do not regenerate from Markdown for localized polish unless the user explicitly requests a full rebuild.

For micro edits, shorten this further: create one temporary copy, apply one targeted repair, run one affected-feature pre/post gate, replace the canonical file, and stop. Do not run whole-document rendering or unrelated formula, figure, table, paragraph, pagination, or submission-package audits. A full audit is reserved for explicit submission delivery or a documented structural escalation.

Before final overwrite, also verify:

- body paragraphs use a consistent verified baseline while headings, captions, tables, equations, and citation fields remain protected exceptions
- native equations are visually calibrated to surrounding body text and use one centered body plus one same-paragraph right-aligned number
- English bibliographies are refreshed from cleaned Zotero metadata, with no literal HTML entities, accidental all-caps personal names, or untranslated display metadata

## Formal Delivery vs Recovery Drafts

This skill distinguishes formal submission output from recovery or working-draft layout output.

Formal submission output:

- uses the citation-aware export chain first
- runs `finalize_submission_docx.py` with `--citation-policy strict`
- fails if live citation fields are absent in citation-managed manuscripts
- fails if Zotero/CSL marker strings are present but Word field-code structure is absent
- in display-formatted citation mode, fails if visible body text still shows unresolved citekeys such as `[@...]`
- in display-formatted citation mode, fails if the bibliography/reference section is empty or inconsistent with the manuscript citekey set
- in Zotero-refresh-ready citation mode, preserves refreshable Zotero fields without forcing visible author-year rendering or bibliography reconstruction
- may replace user-facing final `.docx` files only after all citation, formula, table, figure, garbling, and render checks pass

Recovery or working-draft layout output:

- is allowed only when a readable Word file is needed before citation-aware export has been repaired
- runs `finalize_submission_docx.py` with `--citation-policy warn`
- may repair formulas, tables, captions, figures, pagination, and typography
- must be reported as a recovery draft or working draft
- must not be represented as a formal submission file when live citation fields are absent

Non-citation-managed output:

- may use `--citation-policy off`
- should not be used for empirical manuscripts with citekeys unless the user explicitly abandons live-citation delivery

## Word-only Academic Refinement

Use Word-only refinement when the manuscript is mature and the remaining work is final polish rather than structural drafting.

This mode is designed to prevent a common late-stage failure: a full Markdown-to-Word rebuild fixes one citation or sentence but re-breaks formulas, figure sizing, table indentation, captions, or pagination that had already been manually stabilized.

Allowed in this mode:

- targeted formula and equation-number repair
- table indentation removal, centering, three-line table repair, and width fitting
- figure replacement, aspect-ratio-preserving resizing, and caption normalization
- cover page, abstract, keyword, pagination, and paragraph-format polishing
- citation-field-safe wording edits
- bilingual Word-pair synchronization

Not allowed by default:

- full Markdown-to-Word rebuild for a small local edit
- flattening Zotero or CSL citation fields
- broad whole-document style resets that may damage verified formulas, tables, or figures
- overwriting the active Word file before a temporary output and audit pass
- whole-document formula, figure, table, paragraph, pagination, rendering, or submission-package finalization for a citation-only repair after the Word layout has already been stabilized, unless the user explicitly approves that broader pass

If the task becomes a major structural rewrite or requires rebuilding the citation architecture, return to the manuscript controller and ask whether to temporarily switch back to Markdown-first drafting.

## Academic Submission Finalization

This skill now includes a formal "Academic Submission Finalization" role for empirical paper delivery.

That role covers:

- bilingual `.docx` finalization
- journal-style table normalization
- figure-caption normalization
- native Word formula repair
- chapter pagination
- citation-safe post-processing

Typical finalization responsibilities:

- convert core equations into native Word math objects
- repair inline pseudo-formulas such as `Y_it`, `CR_it`, or `z(...)`
- keep numbered formulas on the same visual line as their equation numbers
- force figures to remain inline rather than floating
- preserve figure aspect ratios rather than stretching images to fill blank space
- separate figure captions from interpretation paragraphs
- preserve caption numbering
- center figure captions and table captions as independent paragraphs
- force ordinary body text and references to left alignment unless explicitly overridden
- force academic table-cell text to centered alignment with explicit zero indentation unless a target-journal profile requires field-specific alignment
- enforce chapter-open page breaks
- verify that citation fields survive post-processing

## Academic Word Finalization Triad

For submission-ready academic Word files, this skill treats formulas, figures, and paragraph/table geometry as three hard gates rather than cosmetic preferences.

### Formula Gate

The formula gate requires:

- native Word OMML equations for display formulas
- visibly centered equation bodies
- right-aligned equation numbers on the same formula paragraph
- no ordinary visible table fallback unless explicitly approved and logged
- true Word subscript/superscript runs for explanatory symbols in prose
- no raw pseudo-formula residue such as `Y_it`, `Return_{im}`, `K_{it}`, or collapsed forms such as `Resilienceit`

### Figure Gate

The figure gate requires:

- inline figures, not floating anchors
- preserved aspect ratios, with no horizontal or vertical stretching
- centered figure paragraphs with zero indentation
- independent centered captions immediately adjacent to figures
- continuous caption numbering
- render QA for pages where figures are large, dense, or near a page break

### Paragraph and Table Geometry Gate

The paragraph/table gate requires:

- ordinary body paragraphs left-aligned by default
- figure captions and table captions centered as independent paragraphs
- academic table cells horizontally centered and vertically centered by default
- table-cell paragraph first-line, left, and right indentation explicitly reset to zero
- OOXML-level indentation safeguards, including `w:firstLineChars="0"`, so WPS/Word cannot reapply Chinese body first-line indentation inside tables
- no fixed row-height or exact-line-height clipping inside ordinary academic tables

If any of these gates fails, the output is a working draft at best and must not be described as formal submission-ready.

## Formula Finalization Pipeline

This skill now treats formulas as a dedicated delivery pipeline rather than as a loose set of cosmetic repairs.

The required pipeline is:

1. detect formula-bearing content
2. build a formula inventory
3. classify each item as display equation, inline symbol, or plain text
4. repair inline symbols through the inline symbol renderer
5. convert display equations through the OMML equation compiler
6. run formula delivery audit before overwrite

This is important because formula failures are not limited to one place. They can appear in:

- numbered empirical models
- measurement formulas
- PageRank or network formulas
- standardization formulas
- inline explanations of symbols immediately below formulas

Without a dedicated pipeline, the workflow becomes reactive and project-specific. With the pipeline, formula handling becomes a reusable finalization discipline.

The underlying lesson is general:

- formula failures are rarely caused by one bad token alone
- they usually come from a missing delivery chain that does not jointly handle display equations, explanatory prose, numbering layout, and final audit

This skill therefore treats formula robustness as a workflow property, not as a one-off patch.

## Renderer Artifact Triage

Not every suspicious formula mark in a rendered PNG/PDF is a real Word defect. Headless renderers may show an isolated stray symbol before a native formula while WPS or Microsoft Word displays the formula correctly.

Default rule:

- Do not rewrite or simplify a formula solely because one renderer shows an isolated special symbol.
- First inspect the DOCX XML for native `m:oMath` or `m:eqArr`.
- Ask the user to confirm the formula in WPS/Microsoft Word when the issue looks like a renderer-only artifact.
- Record the issue in QA notes and decide in the next round whether it needs content repair.

This prevents overcorrecting a healthy native equation and creating new layout regressions.

### Default General Solution

The default cross-project solution is now explicit:

- native Word OMML equations for display formulas
- centered native equation bodies with right-aligned tab-stop numbering on the same numbered paragraph
- formula-specific fitting or controlled native wrapping for overlong equations
- Word-native subscript or superscript runs for explanation prose
- fail-closed audit if orphan numbering, pseudo-formula residue, or collapsed subscripts survive

This is meant to prevent repeated regressions when a new manuscript introduces different variables, longer regression models, or additional measurement formulas.

## Formula Inventory

For formal delivery, the skill should treat formulas as an audited inventory rather than as accidental strings that happen to appear in the manuscript.

The inventory should cover:

- numbered empirical models
- measurement formulas
- weighting or network formulas
- multiline equations
- inline symbolic explanations
- repeated coefficient or Greek-letter forms

Even if a project does not maintain a separate formula manifest, the finalizer should behave as though an implicit inventory exists and audit all detectable formula-bearing content before delivery.

## Inline Symbol Renderer

Not all formula problems belong to display equations. Many appear in the prose that explains them.

The inline symbol renderer is responsible for turning source-like notation into readable Word-native runs, including patterns such as:

- `Return_{im}`
- `AIDisclosure_{it}`
- `AIPatent_{it}`
- `PR_{kt}`
- `K_{it}`
- `N_{ikt}`
- `w_1`, `w_2`
- `α_1`, `β_k`, `μ_i`, `λ_t`
- squared terms like `AIW²`

Its job is to prevent formal delivery from exposing raw `_`, `{}`, `\\sigma`, `\\overline`, or similar markup-like residue in ordinary explanatory paragraphs.

It also must catch collapsed residues that often survive ordinary find-and-replace logic, for example:

- `Resilienceit`
- `AIWit`
- `Outcomeit`
- `Controlsit`
- `w1`, `w2`
- `μi`, `λt`, `εit`

If these appear in explanation prose without true subscript runs, delivery should fail rather than silently passing.

## OMML Equation Compiler

The OMML equation compiler is responsible for display equations.

Its goals are to:

- convert formula text into native Word math objects
- preserve multiline equations as one equation block
- keep equation numbers on the same visual row as the equation
- choose a stable numbering layout

Default strategy:

- short single-line equations should use native equation objects, a center tab stop for the formula body, and a right tab stop for same-line numbering by default
- long or multiline equations should remain native Word math in one numbered equation paragraph whenever possible, so the equation stays complete and the number remains aligned on the final visual line
- overlong formulas should first be handled through equation-only font-size reduction, safe tab-stop tuning, or controlled native wrapping rather than by converting the equation into a visible table
- if a previous DOCX contains an equation paragraph plus a separate orphan number paragraph, the compiler should rebuild them into one native numbered equation paragraph and delete the orphan
- if a long equation is displayed across several native formula rows, place the number on the final continuation row; if that final row is short and begins with tail terms such as `+ μ_i + λ_t + ε_it`, use a right tab stop only on that numbered row so the number cannot stop at the center tab

The key point is that layout choice is an implementation strategy inside the compiler, not the governing policy itself.

## Formula Delivery Audit

Formal delivery must include a dedicated formula audit.

The audit must confirm:

- display equations that should be native math actually contain `m:oMath` or `m:eqArr`
- equation numbers are present, ordered, and stay on the same row as the equation
- orphan number-only paragraphs do not remain after finalization
- long equations are not left as one page-overflowing unbroken row
- multiline equations are not fragmented into unrelated pieces
- explanatory prose does not expose raw source-like strings such as `Stability_{it}`, `CR_{it}`, `\\overline{...}`, or `\\sigma(...)`
- inline variables use true subscript or superscript formatting where required
- collapsed residues such as `Resilienceit`, `Outcomeit`, `w1`, `w2`, `μi`, and `λt` are not delivered as ordinary plain text
- equation containers do not inherit ordinary table borders or clipping-prone line-height settings

Fail-closed rule:

- if raw formula residue survives in a formal delivery DOCX, the file fails formula audit and must not replace the main manuscript deliverable

## Formal Delivery Flow

```mermaid
flowchart TD
    A["Prepare UTF-8 content source"] --> B["Generate temporary DOCX"]
    B --> C["Check citation fields if applicable"]
    C --> D["Apply DOCX post-processing"]
    D --> E["Re-check citation fields"]
    E --> F["Check XML for garbling markers"]
    F --> G["Render and visually inspect when available"]
    G --> H["Replace final DOCX only after all checks pass"]
```

## Mandatory Delivery Audit

A final submission DOCX should not be considered passed unless all of the following are true:

- live citation fields are still present
- no garbling markers appear in OOXML
- body text and references are left-aligned unless the user explicitly requested otherwise
- figure paragraphs are inline and captions remain independent paragraphs
- figure captions and table captions are centered independently from body text
- core formulas remain native Word objects where required
- equation numbers are right-aligned on the same row as their equations
- equation layout tables are borderless and not treated as ordinary three-line tables
- tables preserve academic three-line structure
- academic table-cell paragraphs are centered and explicitly zero-indented at OOXML level, including `firstLineChars=0`
- academic table cells are vertically centered and do not inherit body paragraph first-line indentation
- abstract, major chapters, and references start on new pages where the workflow requires
- temporary exports are cleaned up after delivery

For recovery drafts, run the same structural audit but record missing citation fields as a formal-delivery blocker rather than silently accepting the file.

## Citation-Field Protection

This repository now explicitly treats citation-field protection as a delivery requirement.

For citation-managed manuscripts:

- Zotero or CSL citation fields are protected Word objects, not ordinary text
- post-processing must preserve Word citation fields, field instructions, and field display ranges
- a visually correct file is still a failed deliverable if citation fields disappeared, flattened, or moved citekeys outside fields
- `paragraph.text = ...`, whole-paragraph run reconstruction, broad XML text replacement, and punctuation cleanup must skip paragraphs containing fields
- Word-only citation repairs must use the Micro-Edit Fast Lane and must not trigger broad formula/table/figure/paragraph/pagination rendering or submission-package finalization after the layout has stabilized unless the user explicitly approves that broader pass
- the final check must inspect `word/document.xml` and compare pre/post field counts

Typical markers include:

- `ADDIN ZOTERO_ITEM`
- `CSL_CITATION`

Mandatory audit command:

```bash
python3 "$HOME/.codex/skills/chinese-word-pro/scripts/audit_zotero_fields.py" \
  --docx "<candidate.docx>" \
  --mode strict
```

When preserving an existing manuscript, record the pre-edit counts and require the post-edit counts to match unless the user intentionally adds or removes citations:

```bash
python3 "$HOME/.codex/skills/chinese-word-pro/scripts/audit_zotero_fields.py" \
  --docx "<candidate.docx>" \
  --mode strict \
  --expected-fields "<PRE_EDIT_FIELD_COUNT>" \
  --expected-citekeys "<PRE_EDIT_CITEKEY_COUNT>"
```

The audit passes only when Zotero markers, real Word field-code structure, and field-contained citekeys are present, and no `[@...]` placeholders remain outside fields.

## Zotero Preflight and Recovery

For Zotero-based manuscripts, run the Zotero preflight helper before citation-aware Word export:

```bash
python3 "$HOME/.codex/skills/chinese-word-pro/scripts/zotero_preflight_recover.py" \
  --collection-key "<ZOTERO_COLLECTION_KEY>" \
  --timeout 90 \
  --strict
```

The helper locates Zotero, opens it if needed, waits for the local connector, and tries to open the target collection through Zotero's `zotero://select` URI scheme.

If the scripted path cannot make the collection usable, the workflow may use Computer Use for one GUI recovery attempt to focus Zotero and select the intended collection. If the connector, collection, Better BibTeX, or MCP route still fails, stop and report the error. Do not produce a formal Word file with flattened citations.

When new references were added after the last healthy Word export, require a small live-citation smoke test before full delivery. The helper can audit that smoke DOCX:

```bash
python3 "$HOME/.codex/skills/chinese-word-pro/scripts/zotero_preflight_recover.py" \
  --collection-key "<ZOTERO_COLLECTION_KEY>" \
  --smoke-docx "<SMOKE_TEST_DOCX>" \
  --timeout 90
```

## Garbling and Formula Safety

This skill is designed to catch failures such as:

- replacement characters like `�`
- suspicious runs like `????`
- degraded inline math such as missing Greek letters
- broken subscript forms such as `(_i)` in place of true subscript

When needed, it prefers explicit Word runs and subscript formatting over trusting automatic conversion blindly.

For submission finalization, it also prefers native Word equation objects over plain-text pseudo-formulas whenever the manuscript presents formal empirical models.

The finalizer should recognize both plain pseudo-formulas and Pandoc/LaTeX-style formula strings, including `AIPatent_{it}`, `AIW_{it}`, `Resilience_{it}`, `Channel_{it}`, `Outcome_{it}`, `PR_{kt}`, and `z(...)`. These forms should not survive in Word as source-code-like text when they are display equations or symbol explanations.

## Equation Layout Finalization

Numbered display equations require a stricter Word layout than ordinary paragraphs.

Default layout:

- Use a native Word equation object plus center/right tab stops as the primary strategy: formula body centered, equation number right-aligned.
- Keep multiline formulas as one native math block, not separate formula paragraphs.
- Keep formula numbering on the same visual row as the equation block.
- Do not use visible or ordinary Word tables as the default equation layout strategy.
- Use a borderless equation-layout fallback container only after explicit user approval or documented template necessity.

Required protection:

- Do not let approved fallback equation containers receive ordinary three-line table borders.
- Remove all visible borders from fallback equation containers.
- Remove fixed line spacing and fixed row heights inside fallback equation containers.
- Add enough before/after spacing so multiline equations do not look cramped.
- Check the rendered pages containing the longest formulas; XML structure alone cannot prove that no clipping occurred.

Failure examples:

- equation number appears below the equation
- equation number appears on the left or in an inconsistent position
- equation number appears centered under the formula
- formula body is visibly left-aligned when it should be centered
- fallback-container rules cross through formulas
- multiline formula is clipped because of fixed line height
- formula is correct in XML but visually cramped or cut off in PDF/Word rendering

Command examples:

```bash
# Formal delivery: fail if citation fields are absent.
python3 "$HOME/.codex/skills/chinese-word-pro/scripts/finalize_submission_docx.py" \
  --input-docx temp_export.docx \
  --output-docx final.docx \
  --lang cn \
  --mode journal_submission \
  --citation-policy strict

# Recovery or working draft: repair layout, but warn if citation fields are absent.
python3 "$HOME/.codex/skills/chinese-word-pro/scripts/finalize_submission_docx.py" \
  --input-docx temp_export.docx \
  --output-docx recovery_layout.docx \
  --lang cn \
  --mode journal_submission \
  --citation-policy warn
```

Targeted equation-number repair:

```bash
python3 "$HOME/.codex/skills/chinese-word-pro/scripts/fix_equation_number_tabs.py" \
  --input-docx "<input.docx>" \
  --output-docx "<output.docx>"
```

Use this when native equations already exist but equation numbers are not consistently right-aligned. After running it, render the pages containing the longest formulas and inspect them visually.

## Caption And Chinese Text Cleanup

Formal Chinese or bilingual Word delivery should also clean small typographic issues that are easy to miss.

Caption rules:

- Figure captions and table captions should be independent centered paragraphs.
- Narrative paragraphs such as `表 1 报告了...` are not captions and should not be centered.
- Chinese caption numbering should remain readable, such as `图 2a 标题`.
- English captions should follow the project pattern, such as `Figure 1. Title` and `Table 1. Title`.

Chinese visible-text cleanup:

- Remove unnecessary spaces before Chinese punctuation.
- Remove unnecessary spaces between Chinese characters.
- Remove unnecessary spaces between numbers and Chinese measurement words, such as `1%水平`, `4位`, and `2010至2024年`, unless the journal style requires otherwise.
- Convert visible English punctuation next to Chinese text to Chinese punctuation where safe.

Safety rule:

- Do not edit Zotero field metadata, field instructions, equations, drawings, or other hidden OOXML content merely because it contains English spaces or punctuation.
- Always re-audit citation fields after cleanup.

## Common Failure Modes This Skill Is Meant to Prevent

- Chinese text damaged before DOCX generation
- mixed Chinese and English fonts rendering inconsistently
- tables with wrong indentation or broken three-line rules
- table cells inheriting body first-line indentation even after visible styles appear correct
- clipped figures or unsafe side-by-side layouts
- figures stretched out of their original aspect ratio
- centered captions drifting back to body alignment or body paragraphs being mistaken for captions
- formula text that looks acceptable in Markdown but degrades in Word
- formula numbers that drift into standalone paragraphs or formula tables that inherit three-line table borders
- post-processing that accidentally destroys citation fields

## Repository Contents

- `SKILL.md`: main operating rules
- `references/`: Chinese Word and thesis-format references
- `scripts/`: build and post-process helpers, including submission finalization
- `assets/`: templates and sample inputs

## Relationship to Final Manuscript Delivery

This skill improves Word quality, but it should not by itself decide whether a paper is ready for formal submission delivery.

That final decision belongs to the manuscript workflow controller. In the recommended setup:

- `management-empirical-writer` determines whether formal delivery may proceed
- `chinese-word-pro` makes sure the Word file is structurally safe enough to deliver

## Companion Scripts

- `scripts/build_chinese_word.py`: UTF-8 source to initial Chinese Word generation
- `scripts/postprocess_thesis_docx.py`: legacy thesis-oriented DOCX cleanup
- `scripts/finalize_submission_docx.py`: bilingual journal-submission finalization for formulas, figures, tables, pagination, and citation-safe DOCX delivery
- `scripts/fix_equation_number_tabs.py`: targeted native-equation numbering repair for center/right tab-stop drift, including short continuation-tail rows
- `scripts/audit_zotero_fields.py`: strict Zotero-refresh-ready field audit for pre/post DOCX processing and Word-only citation-safe refinement
- `scripts/zotero_preflight_recover.py`: Zotero launch, collection selection, connector preflight, and optional live-citation smoke DOCX audit
