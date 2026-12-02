# Copyright 2023-2026 Airbus, CS Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Generate ai-coding-agents.svg and ai-coding-agents-white.svg: a 350x250 diagram, with a transparent or a white
background, of how AI coding agents (Claude, Mistral) are used on RS-Python, for slides.

Usage: python3 generate_ai_coding_agents.py (standard library only; see the README to render the PNG)
"""

import base64
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE.parents[1] / "docs" / "_static"
LOGOS = HERE / "logos"

W, H = 350, 250
NAVY, GREY, LINE, GREEN, CLAUDE = "#00205B", "#5B6577", "#9AA3B2", "#1A7F37", "#D97757"

# Card layout: four cards side by side, logos centred on LOGO_Y, label on LBL_Y
M, CW, CY, CH = 8, 66, 36, 76
GAP = (W - 2 * M - 4 * CW) / 3
XS = [M + i * (CW + GAP) for i in range(4)]
CXS = [x + CW / 2 for x in XS]
LOGO_Y, LBL_Y = CY + 29, CY + 64


Box = tuple[float, float, float, float]  # x, y, width, height
At = tuple[float, float, float]  # centre x, centre y, width


def place(box: Box, at: At) -> str:
    """Attributes of a nested <svg> showing box (in the logo's own units), centred on at with its width."""
    cx, cy, width = at
    height = width * box[3] / box[2]
    return (
        f'x="{cx - width / 2:.2f}" y="{cy - height / 2:.2f}" width="{width:.2f}" height="{height:.2f}" '
        f'viewBox="{" ".join(map(str, box))}"'
    )


def logo(path: Path, box: Box, at: At, fill: str = "") -> str:
    """SVG logo, cropped to box and placed at."""
    content = re.search(r"<svg[^>]*>(.*)</svg>", path.read_text(encoding="utf-8"), re.S)
    if not content:
        raise ValueError(f"no <svg> element in {path}")
    fill = f' fill="{fill}"' if fill else ""
    return f"<svg {place(box, at)}{fill}>{content.group(1)}</svg>"


def png_logo(path: Path, size: tuple[int, int], box: Box, at: At) -> str:
    """PNG logo of the given pixel size, embedded, cropped to box and placed at."""
    data = base64.b64encode(path.read_bytes()).decode()
    return (
        f'<svg {place(box, at)}><image width="{size[0]}" height="{size[1]}" '
        f'href="data:image/png;base64,{data}"/></svg>'
    )


def cards() -> list[str]:
    """The four steps: team, AI agents, pull request, customer."""
    p = []
    for i, x in enumerate(XS):
        fill, stroke, width = ("#FDF3EE", CLAUDE, 1.6) if i == 1 else ("#fff", "#CBD3DF", 1.2)
        p.append(
            f'<rect x="{x:.2f}" y="{CY}" width="{CW}" height="{CH}" rx="9" fill="{fill}" stroke="{stroke}" '
            f'stroke-width="{width}"/>',
        )
    # Team: Airbus, and CS Group smaller below it
    p.append(logo(STATIC / "AIRBUS_Blue.svg", (221, 258, 401, 75), (CXS[0], CY + 17, 56)))
    p.append(logo(STATIC / "CS-GROUP.svg", (5.5, 0, 98, 44.3), (CXS[0], CY + 36, 30)))
    # AI agents: Claude and Mistral
    p.append(logo(LOGOS / "claude.svg", (0, 0, 100, 100), (CXS[1] - 16, LOGO_Y, 24), CLAUDE))
    p.append(logo(LOGOS / "mistral.svg", (0, 0, 129, 91), (CXS[1] + 14, LOGO_Y, 28)))
    # Pull request: GitHub
    p.append(logo(LOGOS / "github.svg", (0, 0, 24, 24), (CXS[2], LOGO_Y, 32), "#181717"))
    # Customer: ESA
    p.append(png_logo(STATIC / "ESA_logo_blue_borderless.png", (2049, 792), (46, 39, 1970, 710), (CXS[3], LOGO_Y, 54)))

    labels = ["Team", "AI agents", "Pull Request", "Customer"]
    captions = ["defines the task", "code &amp; test", "automated CI", "validated code"]
    for cx, label, caption in zip(CXS, labels, captions):
        p.append(
            f'<text x="{cx:.2f}" y="{LBL_Y}" text-anchor="middle" font-size="11" font-weight="700" '
            f'fill="{NAVY}">{label}</text>',
        )
        p.append(
            f'<text x="{cx:.2f}" y="{CY + CH + 13}" text-anchor="middle" font-size="10" fill="{GREY}">{caption}</text>',
        )
    for i in range(3):
        p.append(
            f'<line x1="{XS[i] + CW + 3:.2f}" y1="{CY + CH / 2}" x2="{XS[i + 1] - 3:.2f}" y2="{CY + CH / 2}" '
            f'stroke="{LINE}" stroke-width="1.6" marker-end="url(#a)"/>',
        )
    return p


def review_loop() -> list[str]:
    """Human review loop, from the pull request back to the team."""
    y0, y = CY + CH + 19, CY + CH + 35
    a, b = CXS[0], CXS[2]
    mx, tw = (a + b) / 2, 150
    return [
        f'<path d="M{b:.2f} {y0} V{y - 6} Q{b:.2f} {y} {b - 6:.2f} {y} H{a + 6:.2f} Q{a:.2f} {y} {a:.2f} {y - 6} '
        f'V{y0}" fill="none" stroke="{GREEN}" stroke-width="1.6" stroke-dasharray="4 3" marker-end="url(#g)"/>',
        f'<rect x="{mx - tw / 2:.2f}" y="{y - 8}" width="{tw}" height="16" rx="8" fill="#EAF6EC" stroke="{GREEN}" '
        f'stroke-width="1"/>',
        f'<text x="{mx:.2f}" y="{y + 3.6}" text-anchor="middle" font-size="10" font-weight="700" fill="{GREEN}">'
        "✓ human review &amp; approval</text>",
    ]


def benefits() -> list[str]:
    """The three benefits, at the bottom."""
    p = []
    by, bh = 170, 72
    bw = (W - 2 * M - 2 * 8) / 3
    items = [
        ("#E8833A", "Productivity", ["code, tests and", "docs, faster"]),
        (GREEN, "Quality", ["systematic", "tests &amp; CI"]),
        (NAVY, "Control", ["humans decide", "and merge"]),
    ]
    for i, (colour, title, lines) in enumerate(items):
        x = M + i * (bw + 8)
        p.append(f'<rect x="{x:.2f}" y="{by}" width="{bw:.2f}" height="{bh}" rx="8" fill="#F4F6FA"/>')
        p.append(f'<rect x="{x:.2f}" y="{by}" width="4" height="{bh}" rx="2" fill="{colour}"/>')
        p.append(
            f'<text x="{x + 12:.2f}" y="{by + 22}" font-size="13" font-weight="700" fill="{colour}">{title}</text>',
        )
        for j, line in enumerate(lines):
            p.append(f'<text x="{x + 12:.2f}" y="{by + 42 + j * 14}" font-size="10.5" fill="{GREY}">{line}</text>')
    return p


def diagram(background: str = "") -> str:
    """The whole SVG document, with a transparent background or a background of the given colour."""
    arrow = (
        '<marker id="{}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" '
        'orient="auto-start-reverse"><path d="M1 1L9 5L1 9" fill="none" stroke="{}" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round"/></marker>'
    )
    p = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        'font-family="Segoe UI, Arial, sans-serif">',
        f"<defs>{arrow.format('a', LINE)}{arrow.format('g', GREEN)}</defs>",
        *([f'<rect width="{W}" height="{H}" fill="{background}"/>'] if background else []),
        f'<text x="{W / 2}" y="22" text-anchor="middle" font-size="15" font-weight="700" fill="{NAVY}">'
        "AI coding agents on RS-Python</text>",
        *cards(),
        *review_loop(),
        *benefits(),
        "</svg>",
    ]
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + "\n".join(p) + "\n"


def main():
    """Command line entry point."""
    for name, background in (("ai-coding-agents.svg", ""), ("ai-coding-agents-white.svg", "#FFFFFF")):
        out = HERE / name
        out.write_text(diagram(background), encoding="utf-8")
        print(f"written: {out}")


if __name__ == "__main__":
    main()
