---
name: brand-interview
description: Sets up the user's brand for Clip Kit (logo, caption font, colours, names) with a short interview, one question at a time, and writes clip-kit/brand/brand.json. Use before the first clips, or when the user says "my branding", "use my logo", "change my colours" or "set up my brand".
---

# Brand interview

Ask **one question at a time**, wait for the answer, then ask the next. Keep it to these seven. Use the user's own
files; never draw, retype or recreate a logo.

1. **Brand name?** (used for the clip file names)
2. **Logo file?** A PNG with a transparent background is best. If it has a solid background, ask which colour it is
   (a hex code such as `#14150E`); the kit makes exactly that colour transparent. A light logo needs a dark background
   colour in question 5, and the other way round.
3. **Caption font?** A `.ttf` or `.otf` file from the user's brand kit. If they only know the name of a Google font,
   download that font's `.ttf` from github.com/google/fonts with their go. For a variable font, ask which weight
   (for example `ExtraBold`).
4. **Caption colour and accent colour?** The caption colour is for every word; the accent colour marks only positive
   words. Two hex codes.
5. **Background colour?** Used behind screen recordings and wide shots, and as the tint of the logo's glass chip.
6. **Names to spell right?** Brand, product and people names, written exactly as they should appear (ChatGPT, not
   Chatgpt).
7. **Words Whisper may mishear?** Optional. For example "chat gpt" should become "ChatGPT".

Then:

* Copy the logo to `clip-kit/brand/logo.png` and the font to `clip-kit/brand/caption-font.ttf` (or `.otf`, and set the
  name in the file).
* Start from `${CLAUDE_PLUGIN_ROOT}/brand-template/brand.json` and write `clip-kit/brand/brand.json`:

```json
{
  "name": "Brand name",
  "logo": "logo.png",
  "logo_key_background": null,
  "caption_font": "caption-font.ttf",
  "caption_font_variation": "ExtraBold",
  "caption_color": "#FFFFFF",
  "caption_outline": "#111111",
  "accent": "#FFD400",
  "background": "#111111",
  "glass_tint": "#111111",
  "caption_size": 84,
  "caption_max_chars": 14,
  "caption_bottom": 0.84,
  "framed_center": 0.40,
  "logo_chip_height": 0.044,
  "proper_words": ["ChatGPT"],
  "spoken_fixes": {"chat gpt": "ChatGPT"}
}
```

`caption_outline` is a dark colour from the brand (usually the background colour). Leave the size and position numbers
as they are unless the user asks; `--bigger` at render time makes captions 25 percent larger.

Show the user the finished `brand.json` in one short summary and go on with their clips.
