# AI coding agents on RS-Python - slide diagram

Small diagram (350 x 250) for slides, explaining how AI coding agents (Claude, Mistral) are used on RS-Python: the
team defines the task, the agents write the code and the tests, a pull request runs the CI on GitHub, and humans review
and approve every change before it is delivered to ESA. This folder is outside the `docs` folder: it is not part of the
HTML documentation.

| File | Content |
|---|---|
| `ai-coding-agents.svg` | The diagram, vector, transparent background. |
| `ai-coding-agents.png` | The diagram, 1050 x 750 pixels, transparent background, 288 dpi so that PowerPoint inserts it at 350 x 250. |
| `ai-coding-agents-white.svg` | The diagram, vector, white background, for the slides where a transparent background is not possible. |
| `ai-coding-agents-white.png` | The diagram, 1050 x 750 pixels, white background, 288 dpi. |
| `generate_ai_coding_agents.py` | Python generator of the two SVG (standard library only). |
| `logos/` | Logos not already in `docs/_static`. |

The Airbus, CS Group and ESA logos are read from `docs/_static`. The other logos come from:

| Logo | Source |
|---|---|
| `logos/claude.svg` | [Wikimedia Commons, Claude AI symbol](https://commons.wikimedia.org/wiki/File:Claude_AI_symbol.svg) |
| `logos/mistral.svg` | [Wikimedia Commons, Mistral AI logo (2025)](https://commons.wikimedia.org/wiki/File:Mistral_AI_logo_(2025%E2%80%93).svg) |
| `logos/github.svg` | [GitHub Primer Octicons](https://primer.style/octicons/), `mark-github-24` |

## Regenerate

```shell
python presentations/ai-coding-agents/generate_ai_coding_agents.py
```

Then render the PNG with a headless Chromium browser (Chrome or Edge), 3 times the size, transparent background (same
command with `ai-coding-agents-white` for the white background variant):

```shell
chrome --headless --hide-scrollbars --force-device-scale-factor=3 --window-size=350,250 \
    --default-background-color=00000000 --screenshot=ai-coding-agents.png \
    file:///<absolute path>/presentations/ai-coding-agents/ai-coding-agents.svg
```

The texts use the Segoe UI font (Arial or the default sans-serif font when it is not installed).
