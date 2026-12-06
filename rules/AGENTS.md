# Paper Figure Styling & Accessibility Rules

## Legend Placement
- **Embed inside axes first**: Place a figure's legend inside its plot axes whenever clean whitespace exists with zero occlusion of data bars, lines, error/reference markers, annotations, or ticks. Use a crisp white or semi-opaque white background (`framealpha >= 0.92`) with a thin dark border.
- **Top fallback & shared legends**: When clean inside whitespace is unavailable or when a legend is shared across multiple panels, place the legend **above** the plot/figure.
- **Never at bottom**: NEVER place any legend below plot axes or below subfigure captions.

## Colorblind & Low-Vision Accessibility
- **Colorblind-safe, grayscale-distinguishable palette**: Use an Okabe–Ito or Paul Tol palette whose colors remain distinct in luminance when printed in grayscale. Never encode distinctions solely via red vs. green or hue alone.
- **Mandatory redundant non-color encoding**:
  - **Bar / stacked-bar / horizontal-bar charts**: Assign each series a distinct hatch pattern (e.g., `""`, `"///"`, `"..."`, `"xxx"`, `"\\\\\\"`) and crisp dark borders (`edgecolor=DARK`, `linewidth ~ 0.55–0.65`, `hatch.linewidth ~ 0.6`).
  - **Line / scatter plots**: Differentiate every series with both distinct linestyles (`-`, `--`, `-.`, `:`) and distinct marker shapes (`o`, `s`, `^`, `D`, `v`) with crisp contrast edges.
- **Legible handles & non-color callouts**: Keep legend swatches/lines large and clear (`handlelength >= 1.6`). Add words or symbols (`†`, `(leftmost bar)`, etc.) to callouts rather than color-only references (e.g., avoid `"Blue labels mark X"`).
- **Screen-reader alt-text**: Always provide an informative LaTeX `\Description{...}` on every figure.

## Captions & Subfigure Titles
- **Single figures**: Place the LaTeX `\caption{...}` below the graphic and omit any redundant outer title above the plot.
- **Multiple subfigures (preferred `subcaption` layout)**: Compose independent panel PDFs with LaTeX `subcaption` (`\begin{subfigure}[b]{...}...\caption{...}\end{subfigure}`), placing `(a)`, `(b)`, `(c)` and concise explanatory text **below** each subfigure. Set `\captionsetup[subfigure]{font=small}` so subfigure captions inherit the paper's exact serif font family and match caption/body scale.
- **Composite fallback**: Only when panels tightly share axes or form an integrated composite diagram, keep a single composite PDF and render subfigure titles `(a) ...`, `(b) ...` **below** their respective panels in `9.5pt` serif (`Nimbus Roman` or `Liberation Serif`) matching body typography.

## Verification Checklist
- Keep all figure PDFs single-page, embedded-font pure vector graphics (zero rasterized curves/text) and verify at 200 DPI before sign-off for zero overlap, zero clipping, crisp hatches, and balanced caption wrapping.
