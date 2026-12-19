# Inspect the annotation input and list output

Open a linked editor graph in ComfyUI or read its paired API file. These
controls require the Omoide annotation pack, its CPU ONNX runtime and the
pinned `model.onnx` and `selected_tags.csv` described in the
[pack setup](../README.md). They use solid colours so you can inspect the
data flow without connecting a personal image or the Omoide bridge.

## One wide input

A 448 × 224 blue rectangle enters the tagger. It is centred between two
112 px white bands before inference. The source preview retains the
original rectangle. In the annotation JSON, check
`model.preprocessing.square_padding` for `centered-white` and
`model.preprocessing.channel_order` for `BGR`. The swatch is a
preprocessing control. Its predicted tags have no expected meaning.

[Editor graph](wide-swatch.ui.json) · [API graph](wide-swatch.api.json)

## Two images in one batch

Follow the blue and amber inputs into the batch node in that order.
The tagger emits one canonical JSON string per member through its list
output. Expect two documents. Preview tools may show only the final
member. Inspect the list at the output when counting documents.
Swapping the two input wires reverses their order. The graph has no
dataset writer or caption side effects.

[Editor graph](ordered-batch.ui.json) · [API graph](ordered-batch.api.json)

## Verification

These are unrendered pack examples. The installed node schemas and all
links were checked, including conversion from API to editor and back.
The preprocessing checks used arrays of constant RGB values. No ONNX
inference ran.
