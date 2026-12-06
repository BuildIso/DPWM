# DPWM

Detection Program World Map is an open information research project designed to document conflicting claims, compare their supporting evidence and make disagreements easier to explore.

## Project goals

- Document claims from identifiable information sources.
- Connect claims addressing the same subject.
- Highlight potential contradictions without assuming that both positions are equally supported.
- Preserve references and publication dates.
- Make the development of information visible over time.
- Provide an accessible public interface for exploring documented disagreements.

## Project structure

```text
DPWM/
├── .github/
│   └── workflows/
├── docs/
├── schemas/
│   └── claim.schema.json
├── site/
│   ├── assets/
│   ├── data/
│   │   ├── archive/
│   │   ├── contributions/
│   │   ├── metadata/
│   │   ├── pending/
│   │   ├── regions/
│   │   ├── rejected/
│   │   ├── reports/
│   │   ├── sources/
│   │   ├── topics/
│   │   ├── verified/
│   │   └── claims.json
│   └── index.html
├── LICENSE
└── README.md
```

## Data model

Every claim has a unique identifier, title, category, topic, optional geographical location, documented positions and original references.

Sources should be identifiable and accessible. Dates and evidence summaries should be included whenever available.

## Methodology

DPWM distinguishes between a claim, its source, its supporting evidence and the interpretation of that evidence.

A detected contradiction is a research lead, not a verdict. Different dates, definitions, geographical scopes and methodologies can explain apparent disagreements.

The platform does not determine truth through popularity, votes or source counts.

## Website

The public interface is located in the `site` directory and is designed for GitHub Pages.

## Contributing

Contributions should include original references, clear descriptions and enough context to assess the claims being compared.

Unverified submissions must remain separate from reviewed records.

## Technology

- HTML
- CSS
- JavaScript
- JSON
- Leaflet
- OpenStreetMap

## License

MIT
