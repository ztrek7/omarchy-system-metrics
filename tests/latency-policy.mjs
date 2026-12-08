// Exercise the widget's actual probe gate without loading a desktop or pinging.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const source = readFileSync(new URL("../BarWidget.qml", import.meta.url), "utf8");
const enabled = source.match(/readonly property bool latencyEnabled: ([\s\S]*?\n  \})\)/)?.[1] + ")";
const probe = source.match(/function probeLatency\(\) \{[\s\S]*?\n  \}/)?.[0];
assert.ok(probe, "Widget probe function must be found");

for (const [items, expected] of [
  [["cpu", "mem"], false],
  [[], false],
  [["cpu", "ping"], true],
  [["latency"], true],
  [["PING"], true],
]) {
  const context = { items, latencyProbe: { running: false } };
  vm.runInNewContext(`const latencyEnabled = ${enabled}; ${probe}; probeLatency();`, context);
  assert.equal(context.latencyProbe.running, expected, JSON.stringify(items));
}

let starts = 0;
const context = {
  items: ["ping"],
  latencyProbe: { get running() { return true; }, set running(_) { starts++; } },
};
vm.runInNewContext(`const latencyEnabled = ${enabled}; ${probe}; probeLatency();`, context);
assert.equal(starts, 0, "An active probe must not be started again");

// Omarchy 4.5/4.6 compliance checks: PlainText on Text elements, Style.duration
// on animations, ShellIpc for fast socket IPC, and qualified Commons.Color so
// Qt 6.12's QtQuick.Color type does not shadow it.
const textBlocks = [...source.matchAll(/\bText\s*\{[\s\S]*?\n          \}/g)].map((m) => m[0]);
assert.ok(textBlocks.length >= 2, "Expected icon and value Text elements");
for (const block of textBlocks) {
  assert.match(block, /textFormat:\s*Text\.PlainText/, "Every Text element must use Text.PlainText");
}
assert.doesNotMatch(source, /\bduration:\s*\d+/, "Animation durations must go through Style.duration(...)");
assert.match(source, /\bShellIpc\s*\{/, "Widget should use ShellIpc");
assert.doesNotMatch(source, /\bIpcHandler\s*\{/, "Widget should not use raw IpcHandler");
assert.match(source, /^import qs\.Commons as Commons$/m, "Widget must import qs.Commons as Commons");
assert.doesNotMatch(source, /(?<![.\w])Color\./, "Use Commons.Color.* so Qt 6.12 QtQuick.Color does not shadow Color");

// Initial gpumem state must be unset (-1) so it renders a dash before first sample.
assert.match(source, /property real gpuMemUsedMb:\s*-1\b/);

// Exercise settings guardrails and NaN-safe formatters directly from BarWidget.qml.
const finiteSettingFn = source.match(/function finiteSetting\(name, fallback\) \{[\s\S]*?\n  \}/)?.[0];
const formatPercentFn = source.match(/function formatPercent\(value\) \{[\s\S]*?\n  \}/)?.[0];
const formatBytesFn = source.match(/function formatBytes\(bytes, unitSuffix\) \{[\s\S]*?\n  \}/)?.[0];
const formatLatencyFn = source.match(/function formatLatency\(ms\) \{[\s\S]*?\n  \}/)?.[0];
assert.ok(finiteSettingFn && formatPercentFn && formatBytesFn && formatLatencyFn, "Expected helper functions");

const helpers = vm.runInNewContext(`
  let _settings = {};
  function setting(name, fallback) {
    const v = _settings[name];
    return v === undefined || v === null ? fallback : v;
  }
  ${finiteSettingFn}
  ${formatPercentFn}
  ${formatBytesFn}
  ${formatLatencyFn}
  ({ setSettings(s) { _settings = s; }, finiteSetting, formatPercent, formatBytes, formatLatency })
`);

helpers.setSettings({ interval: "abc", latencyInterval: "", alertPercent: false, latencyAlertMs: "200" });
assert.equal(helpers.finiteSetting("interval", 2), 2);
assert.equal(helpers.finiteSetting("latencyInterval", 5), 5);
assert.equal(helpers.finiteSetting("alertPercent", 90), 90);
assert.equal(helpers.finiteSetting("latencyAlertMs", 150), 200);

for (const bad of [-1, NaN, Infinity, -Infinity]) {
  assert.equal(helpers.formatPercent(bad), "—");
  assert.equal(helpers.formatBytes(bad), "—");
  assert.equal(helpers.formatLatency(bad), "—");
}

// Non-array items and empty latencyTarget must fall back cleanly.
const itemsExpr = source.match(/readonly property var items:\s*(\{[\s\S]*?\n  \})/)?.[1];
const targetExpr = source.match(/readonly property string latencyTarget:\s*(\{[\s\S]*?\n  \})/)?.[1];
assert.ok(itemsExpr && targetExpr, "Expected items and latencyTarget expressions");

const resolvedFallback = vm.runInNewContext(`
  const defaultItems = ["cpu", "mem", "gpu", "gpumem", "down", "up", "ping"];
  function setting(name, fallback) {
    if (name === "items") return "cpu";
    if (name === "latencyTarget") return "   ";
    return fallback;
  }
  ({ items: (() => ${itemsExpr})(), target: (() => ${targetExpr})() })
`);
assert.deepEqual(Array.from(resolvedFallback.items), ["cpu", "mem", "gpu", "gpumem", "down", "up", "ping"]);
assert.equal(resolvedFallback.target, "dns");

// Live latencyTarget change invalidates in-flight output and schedules re-probe.
const targetChangeBody = source.match(/onLatencyTargetChanged:\s*\{([\s\S]*?\n  )\}/)?.[1];
const readHandler = source.match(/id:\s*latencyProbe[\s\S]*?onRead:\s*function \(line\)\s*\{([\s\S]*?\n      )\}/)?.[1];
assert.ok(targetChangeBody && readHandler, "Expected target-change and latency onRead handlers");

const staleState = vm.runInNewContext(`
  const root = {
    latencyMs: 12.5,
    latencyGeneration: 0,
    latencyStale: false,
    probed: 0,
    probeLatency() { this.probed++; },
  };
  const latencyProbe = { running: true, generation: 0 };
  let latencyMs = root.latencyMs;
  let latencyGeneration = root.latencyGeneration;
  let latencyStale = root.latencyStale;
  function probeLatency() { root.probeLatency(); }
  // Target changes while probe generation 0 is in flight.
  (() => { ${targetChangeBody} })();
  root.latencyMs = latencyMs;
  root.latencyGeneration = latencyGeneration;
  root.latencyStale = latencyStale;
  // Stale stdout from generation 0 arrives and must be ignored.
  ((line) => { ${readHandler} })("9.4");
  const afterStale = root.latencyMs;
  // New probe at generation 1 arrives and is accepted.
  latencyProbe.generation = root.latencyGeneration;
  ((line) => { ${readHandler} })("4.2");
  ({ afterStale, afterFresh: root.latencyMs, staleFlag: root.latencyStale, probed: root.probed })
`);
assert.equal(staleState.afterStale, -1);
assert.equal(staleState.afterFresh, 4.2);
assert.equal(staleState.staleFlag, true);
assert.equal(staleState.probed, 0);

console.log("Latency probe policy: passed");
