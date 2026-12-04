---
name: alpinedescent-mermaid
description: >-
  Project-specific conventions for creating and updating Mermaid diagrams
  (in Markdown blocks or .mmd files) for the alpinedescent repository, matching
  the layout, status legend, and color palette used in README.md.
---

# Alpinedescent Mermaid Conventions

Lightweight project guide for authoring Mermaid diagrams consistent with
[README.md](../../README.md). Use alongside `draw-mermaid` for general syntax
and `export-mermaid` when rendering to PNG/SVG.

## 1. Layout and Structure

- **Direction**: Default to `flowchart LR` for pipeline and evaluation flows; use `flowchart TD` when fanning out to many parallel branches or document classes.
- **Balanced Aspect Ratio (Avoid Stretching)**:
  - Wrap node labels with `<br/>` so each line stays under ~35 characters (prevents wide horizontal stretching).
  - Keep edge labels to 1–3 words (long edge labels force wide gaps between ranks).
  - Never chain 4+ nodes vertically (`A --> B --> C --> D`) inside a `direction TB` subgraph; split parallel items into 2–3 compact subgraphs instead.
- **Subgraphs**: Group related components into `subgraph Id["Title"]` blocks
  with an explicit `direction TB` or `direction LR`.
- **Status Legend**: Include a `subgraph Legend["Legend"]` (`direction TB`) at
  the top/left of the diagram whenever nodes represent implementation status or
  alternatives.

## 2. Node Labels and Links

- Wrap all labels in double quotes: `ID["Label"]`.
- Use `<br/>` for a short status or metric subtitle:
  `G1["Keera Gateway<br/>(Current Approach)"]`.
- For external references, append `↗` to the label and add a `click` directive:
  ```mermaid
  G2["Kev + Apertus Base ↗<br/>(Alternative — To Validate)"]
  click G2 "https://example.com" "Tooltip"
  ```

## 3. Status Color Palette (`style` directives)

Apply explicit `style` directives at the bottom of the diagram to distinguish
status:

| Role | Style |
| --- | --- |
| **Current / Implemented** | `fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b` |
| **Alternative (To Validate)** | `fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827` |
| **Placeholder / Not Yet Implemented** | `fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151` |
| **Standard Pipeline Node** | `fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827` |
| **Subgraph Container** | `fill:#f9fafb,stroke:#374151,color:#111827` |
| **Legend Container** | `fill:#ffffff,stroke:#111827,color:#111827` |

## 4. Minimal Template

```mermaid
flowchart LR
    subgraph Legend["Legend"]
        direction TB
        L1["Implemented"]
        L2["Alternative (To Validate)"]
        L3["Not Yet Implemented"]
    end

    A["Input"] --> B["Implemented Step"] --> C["Planned Step"]

    style Legend fill:#ffffff,stroke:#111827,color:#111827
    style L1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style L2 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style L3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style A fill:#f9fafb,stroke:#111827,stroke-width:2px,color:#111827
    style B fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style C fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
```
