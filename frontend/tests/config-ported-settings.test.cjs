// Upstream puts settings controls in components/configuration/*Section.tsx, but
// this fork's ConfigurationPage renders its General and Tagging tabs inline.
// A merge can therefore compile while a new setting has no reachable control.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const page = fs.readFileSync(
  path.join(__dirname, "../src/pages/ConfigurationPage.tsx"),
  "utf8",
);
const settings = {
  general: ["write_location_to_files", "write_xmp_sidecars", "tinge_executable"],
  tagging: [
    "learn_from_feedback",
    "photo_views",
    "backend",
    "ram_model_path",
    "similarity_threshold",
  ],
};

for (const [section, keys] of Object.entries(settings)) {
  for (const key of keys) {
    test(`ConfigurationPage edits ${section}.${key}`, () => {
      assert.match(
        page,
        new RegExp(`handleValueChange\\(\\s*"${section}",\\s*"${key}"`),
      );
    });
  }
}

test("ConfigurationPage shows the RAM++ download status", () => {
  assert.match(page, /<RamModelDownloadStatus\b/);
});
