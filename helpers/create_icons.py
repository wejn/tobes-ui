#!/usr/bin/env python3
"""Simple generator of text (unicode) icons"""

# pylint: disable=too-many-arguments,too-many-positional-arguments

import os

from PIL import Image, ImageDraw, ImageFont

def create_text_icon(text, font, size, output_path, tunex=0, tuney=0, fill='black'):
    """Create icon from text"""

    if os.path.isfile(output_path):
        print(f"+ {output_path} already exists (skip)")
    else:
        print(f"- {output_path} generating...")

    img = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)

    font_size = int(size * 0.8)
    try:
        font = ImageFont.truetype(font, font_size)
    except IOError:
        font = ImageFont.load_default()

    center = (size // 2 + tunex * size, size // 2 + tuney * size)
    draw.text(center, text, font=font, fill=fill, anchor="mm")

    img.save(output_path)

if __name__ == "__main__":
    def main():
        """Main, duh?"""
        font = '/usr/share/fonts/truetype/noto/NotoSansMath-Regular.ttf'
        create_text_icon("→", font, 24, "tobes_ui/icons/hist_forward.png")
        create_text_icon("→", font, 48, "tobes_ui/icons/hist_forward_large.png")
        create_text_icon("←", font, 24, "tobes_ui/icons/hist_back.png")
        create_text_icon("←", font, 48, "tobes_ui/icons/hist_back_large.png")
        create_text_icon("⇤", font, 24, "tobes_ui/icons/hist_start.png")
        create_text_icon("⇤", font, 48, "tobes_ui/icons/hist_start_large.png")
        create_text_icon("⇥", font, 24, "tobes_ui/icons/hist_end.png")
        create_text_icon("⇥", font, 48, "tobes_ui/icons/hist_end_large.png")
        font = '/usr/share/fonts/truetype/noto/NotoSansSymbols2-Regular.ttf'
        create_text_icon("🗘", font, 24, "tobes_ui/icons/refresh.png", 0, 0.1)
        create_text_icon("🗘", font, 48, "tobes_ui/icons/refresh_large.png", 0, 0.1)

        font = '/usr/share/fonts/truetype/noto/NotoSansMath-Regular.ttf'
        create_text_icon("⤒𝟷", font, 24, "tobes_ui/icons/yrange_fix.png", 0, 0)
        create_text_icon("⤒𝟷", font, 48, "tobes_ui/icons/yrange_fix_large.png", 0, 0)
        create_text_icon("⤒∀", font, 24, "tobes_ui/icons/yrange_global_fix.png", 0, 0.05)
        create_text_icon("⤒∀", font, 48, "tobes_ui/icons/yrange_global_fix_large.png", 0, 0.05)

        font = '/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf'
        create_text_icon("ℓᵧ", font, 24, "tobes_ui/icons/log_yscale.png", 0, -0.1)
        create_text_icon("ℓᵧ", font, 48, "tobes_ui/icons/log_yscale_large.png", 0, -0.1)

        create_text_icon("a‸", font, 24, "tobes_ui/icons/name.png", 0, -0.1)
        create_text_icon("a‸", font, 48, "tobes_ui/icons/name_large.png", 0, -0.1)

        font = '/usr/share/fonts/opentype/freefont/FreeSerif.otf'
        create_text_icon("❌", font, 24, "tobes_ui/icons/remove.png", 0, 0, 'darkred')
        create_text_icon("❌", font, 48, "tobes_ui/icons/remove_large.png", 0, 0, 'darkred')

        font = '/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf'
        create_text_icon("co", font, 24, "tobes_ui/icons/capture_opts.png", 0, -0.1, 'purple')
        create_text_icon("co", font, 48, "tobes_ui/icons/capture_opts_large.png", 0, -0.1, 'purple')
        create_text_icon("go", font, 24, "tobes_ui/icons/graph_opts.png", 0, -0.1, 'darkorange')
        create_text_icon(
            "go", font, 48, "tobes_ui/icons/graph_opts_large.png", 0, -0.1, 'darkorange'
        )
        create_text_icon("ao", font, 24, "tobes_ui/icons/app_opts.png", 0, -0.1, 'navy')
        create_text_icon("ao", font, 48, "tobes_ui/icons/app_opts_large.png", 0, -0.1, 'navy')
        create_text_icon("h", font, 24, "tobes_ui/icons/history.png", 0, -0.1, 'crimson')
        create_text_icon("h", font, 48, "tobes_ui/icons/history_large.png", 0, -0.1, 'crimson')
        create_text_icon("ac", font, 24, "tobes_ui/icons/auto_capture.png", 0, -0.1, 'darkgreen')
        create_text_icon(
            "ac", font, 48, "tobes_ui/icons/auto_capture_large.png", 0, -0.1, 'darkgreen'
        )
        create_text_icon("s", font, 24, "tobes_ui/icons/snapshot.png", 0, -0.1, 'darkgoldenrod')
        create_text_icon(
            "s", font, 48, "tobes_ui/icons/snapshot_large.png", 0, -0.1, 'darkgoldenrod'
        )
        create_text_icon("L", font, 24, "tobes_ui/icons/hist_live.png", 0, -0.1, 'darkgoldenrod')
        create_text_icon(
            "L", font, 48, "tobes_ui/icons/hist_live_large.png", 0, -0.1, 'darkgoldenrod'
        )

    main()
