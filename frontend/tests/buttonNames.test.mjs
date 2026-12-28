import { test } from "node:test";
import assert from "node:assert/strict";
import { globSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parse } from "vue/compiler-sfc";

const TEXT = 2;
const INTERPOLATION = 5;
const SRC = fileURLToPath(new URL("../src/", import.meta.url));

test("every icon-only Button in the app has a label", () => {
  const files = globSync("**/*.vue", { cwd: SRC });
  assert.ok(files.length);
  const unnamed = files.flatMap((file) =>
    unnamedButtons(readFileSync(SRC + file, "utf8")).map(
      (line) => `src/${file}:${line}`
    )
  );
  assert.deepEqual(unnamed, []);
});

test("an icon without a label is unnamed, and a tooltip does not name it", () => {
  for (const button of [
    `<Button icon="lucide-x" />`,
    `<Button :icon="icon" tooltip="Close" />`,
    `<Button icon="lucide-x" label="" />`,
    `<Button icon="lucide-x" aria-label="Close" />`,
    `<Button icon="lucide-x">Close</Button>`,
    `<Button><template #icon><span class="lucide-x" /></template></Button>`,
    `<Button> <!-- Close --> <span class="lucide-x" /> <i /></Button>`,
  ])
    assert.equal(
      unnamedButtons(`<template>${button}</template>`).length,
      1,
      button
    );
});

test("a label, text or bound props name a Button", () => {
  for (const button of [
    `<Button icon="lucide-x" label="Close" />`,
    `<Button icon="lucide-x" :label="name" />`,
    `<Button>Close</Button>`,
    `<Button><span>{{ name }}</span></Button>`,
    `<Button v-bind="actionButtonProps(isMobile, 'lucide-x', 'Close')" />`,
  ])
    assert.deepEqual(
      unnamedButtons(`<template>${button}</template>`),
      [],
      button
    );
});

function unnamedButtons(source) {
  const { template } = parse(source).descriptor;
  return template
    ? descendants(template.ast).filter(isUnnamed).map(lineOf)
    : [];
}

function descendants(node) {
  return (node.children || []).flatMap((child) => [
    child,
    ...descendants(child),
  ]);
}

function isUnnamed(node) {
  if (node.tag !== "Button" || hasProp(node, "label")) return false;
  if (hasProp(node, "icon") || hasIconSlot(node)) return true;
  return !hasBoundProps(node) && !descendants(node).some(isText);
}

function hasProp(node, name) {
  return node.props.some(
    (prop) =>
      (prop.name === name && prop.value?.content) || prop.arg?.content === name
  );
}

function hasIconSlot(node) {
  return node.children.some(
    (child) => child.tag === "template" && hasProp(child, "icon")
  );
}

function hasBoundProps(node) {
  return node.props.some((prop) => prop.name === "bind" && !prop.arg);
}

function isText(node) {
  return (
    node.type === INTERPOLATION || (node.type === TEXT && node.content.trim())
  );
}

function lineOf(node) {
  return node.loc.start.line;
}
