# Inspect evaluation parameters

These small ComfyUI graphs expose the values that would reach a sampler.
Open the editor file in ComfyUI or inspect its paired API file as JSON.
Both need the Omoide evaluation pack and core Preview Any nodes. Neither
loads a LoRA, checkpoint or dataset.

## Size limits and alignment

Follow the width and height wires back to the same input. The JSON
requests 1539 × 1001. The width stops at 1536. The height rounds down to
992, the nearest lower multiple of 16. The third branch preserves the
original JSON. Try 511 × 513 to see both dimensions reach 512.

[Editor graph](bounded-canvas.ui.json) · [API graph](bounded-canvas.api.json)

## Fallbacks and numeric bounds

A nonnumeric seed falls back to 1. Zero steps becomes 1 and CFG 18
becomes 15. Replace the JSON with `{}` to compare the default seed of 1,
28 steps and CFG 4. The example deliberately leaves prompt strings empty.

[Editor graph](sampler-bounds.ui.json) · [API graph](sampler-bounds.api.json)

## Verification

These are unrendered pack examples. The installed node schemas and all
links were checked, including conversion from API to editor and back.
The parameter helper was checked directly. No graph ran.
