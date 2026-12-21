import assert from "node:assert/strict";
import { test } from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import PersonCard from "../src/components/PersonCard";
import TaggingSection from "../src/components/configuration/TaggingSection";
import type { AppConfig } from "../src/types";
import { useTagStore } from "../src/stores/useTagStore";
import { createTag, assignTag } from "../src/services/tagging";
import { deleteTag, removeTagFromMedia, removeTagFromPerson } from "../src/services/tagActions";

// Fork: PersonCard renders through SelectableTileFrame and has no size prop;
// the name and count stay visible and the hover title carries both.
test("people cards show the name and count and repeat both in the tooltip", () => {
  globalThis.window = { runtimeConfig: {} } as Window & typeof globalThis;
  const person = { id: 1, name: "Alexandra Montgomery", appearance_count: 1234 };
  const markup = renderToStaticMarkup(
    <MemoryRouter><PersonCard person={person} /></MemoryRouter>
  );
  assert.match(markup, /title="Alexandra Montgomery · 1234 media"/);
  assert.match(markup, />Alexandra Montgomery</);
  assert.match(markup, />1234 media</);
});

test("every successful tag edit notifies views and failed edits do not", async () => {
  const originalFetch = globalThis.fetch;
  const requests: { url: string; method: string | undefined }[] = [];
  try {
    globalThis.fetch = async (url, options) => {
      requests.push({ url: String(url), method: options?.method });
      return new Response(options?.method === "POST" && url === "/api/tags/"
        ? JSON.stringify({ id: 42, name: "woman" }) : null, { status: 200 });
    };
    const start = useTagStore.getState().version;
    assert.equal((await createTag("woman")).id, 42);
    await assignTag("media", 1, 42);
    await assignTag("person", 2, 42);
    await removeTagFromMedia(1, 42);
    await removeTagFromPerson(2, 42);
    await deleteTag(42);
    assert.equal(useTagStore.getState().version, start + 6);
    assert.deepEqual(requests.map(request => request.method), [
      "POST", "POST", "POST", "DELETE", "DELETE", "DELETE",
    ]);

    globalThis.fetch = async () => new Response(JSON.stringify({ detail: "Save failed" }), { status: 500 });
    await assert.rejects(createTag("cat"), /Save failed/);
    assert.equal(useTagStore.getState().version, start + 6);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("tagging controls expose image coverage and the optional local RAM model", () => {
  const tagging = {
    auto_tagging: true, use_default_tags: true, custom_tags: [],
    backend: "clip", photo_views: "center", similarity_threshold: 0.2,
    target_precision: 0.9, learn_from_feedback: true, tag_descriptions: {},
    calibrated_thresholds: {}, ram_model_path: null,
  } as AppConfig["tagging"];
  const render = (backend: "clip" | "hybrid") => renderToStaticMarkup(
    <TaggingSection config={{ tagging: { ...tagging, backend } } as AppConfig}
      onValueChange={() => {}} />
  );
  const clip = render("clip");
  assert.match(clip, /Photo coverage/);
  assert.match(clip, /Learn from tag corrections/);
  assert.doesNotMatch(clip, /RAM\+\+ model file/);
  const hybrid = render("hybrid");
  assert.match(hybrid, /RAM\+\+ model file/);
  assert.match(hybrid, /download RAM\+\+ automatically after saving/);
  assert.match(hybrid, /Save settings to prepare RAM\+\+ automatically/);
});
