# Inspect repair parameters and protected regions

Open the editor file in ComfyUI or read the paired API graph. Both
examples use the Omoide repair pack and synthetic inputs. They leave the
dataset, repair bridge and save path untouched.

## Default instruction

The instruction contains only spaces. Trace the fallback tile instruction
to the first preview and the seed of 0 to the second. The third preview
retains the input JSON with its negative seed. Supply a nonblank
`prompt` in that JSON to override the fallback.

[Editor graph](repair-defaults.ui.json) · [API graph](repair-defaults.api.json)

## Two regions and one protected box

This graph also needs **Mask to SEGS** from ComfyUI Impact Pack. It places
two 64 × 80 rectangles at x = 24 and x = 216 on a 320 × 160 mask. Leave
`combined` off so each rectangle becomes a separate segment. The image
preview shows both original regions. Read the two counts to see what the
filter would retain.

| Margin | Keep inside | Kept | Dropped | Region retained |
| --- | --- | --- | --- | --- |
| 8 | false | 1 | 1 | Right |
| 8 | true | 1 | 1 | Left |
| 160 | false | 0 | 2 | None |

The protected box spans x = 40 through 68. With 160 px of margin its
right edge reaches 228 and overlaps the second rectangle. Any overlap
counts, even when the whole segment does not fit inside the box.

[Editor graph](protect-one-box.ui.json) · [API graph](protect-one-box.api.json)

## Verification

These are unrendered pack examples. The installed node schemas and all
links were checked, including conversion from API to editor and back.
The expected counts were checked with the filter on synthetic bounding
boxes. No graph ran.
