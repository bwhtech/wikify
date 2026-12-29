// Mermaid rendering for markdown previews.
//
// Mermaid is a real frontend dependency loaded through a dynamic `import()`, so Vite
// code-splits it into its own chunk (~3 MB) that is fetched only when a preview
// actually contains a diagram. The Frappe Wiki app is NOT a dependency here: it ships
// mermaid only as a hashed chunk inside its own SPA bundle, so `/assets/wiki/js/...`
// 404s and every diagram used to degrade silently to a plain code block. If some other
// app on the site happens to have published `window.wikiGetMermaid`, we take it as a
// free fast path, but nothing depends on it.

import { DiagramCache } from "./diagramCache";
import "./mermaid.css";

const cache = new DiagramCache(50);
// The source and theme of each figure on a page, so a theme change can draw it again.
const drawn = new WeakMap();
let mermaidPromise = null;
let renderQueue = Promise.resolve();
let counter = 0;

async function getMermaid() {
	if (!mermaidPromise) {
		mermaidPromise = window.wikiGetMermaid
			? Promise.resolve(window.wikiGetMermaid())
			: import("mermaid").then((module) => module.default);
	}
	return mermaidPromise;
}

function getTheme() {
	if (window.wikiMermaidThemeConfig) return JSON.stringify(window.wikiMermaidThemeConfig());
	const isDark = document.documentElement.getAttribute("data-theme") === "dark";
	return JSON.stringify({ theme: isDark ? "dark" : "default" });
}

function formatFailure(source, message) {
	const figure = document.createElement("div");
	figure.className = "mermaid-figure mermaid-figure-failed";
	figure.setAttribute("data-mermaid-done", "");

	const chip = document.createElement("p");
	chip.className =
		"mermaid-error-chip inline-flex items-center gap-1 rounded-4 border border-outline-red-2 bg-surface-red-1 px-2 py-1 text-xs text-ink-red-3";
	// Mermaid parse errors carry a multi-line ASCII caret diagram; the first line names
	// the problem and the source below already shows where it is.
	chip.textContent = `Diagram failed to render — ${String(message).split("\n")[0]}`;

	const code = document.createElement("pre");
	code.className = "mermaid-error-source";
	code.textContent = source;

	figure.append(chip, code);
	return figure;
}

// Mermaid keeps one global config, so a theme must not change while another diagram renders.
function renderSvg(mermaid, source, theme) {
	counter += 1;
	const id = `wikify-mermaid-${counter}`;
	const job = renderQueue.then(() =>
		cache.svgFor(JSON.stringify([theme, source]), id, async () => {
			mermaid.initialize({
				startOnLoad: false,
				securityLevel: "strict",
				...JSON.parse(theme),
			});
			try {
				return (await mermaid.render(id, source)).svg;
			} finally {
				// A failed render leaves mermaid's offscreen sandbox element behind.
				document.getElementById(`d${id}`)?.remove();
			}
		})
	);
	renderQueue = job.catch(() => {});
	return job;
}

async function drawFigure(mermaid, source) {
	let theme;
	let svg;
	try {
		do {
			theme = getTheme();
			svg = await renderSvg(mermaid, source, theme);
		} while (theme !== getTheme());
	} catch (error) {
		return formatFailure(source, error.message || "invalid mermaid syntax");
	}
	const figure = document.createElement("div");
	figure.className = "mermaid-figure";
	figure.setAttribute("data-mermaid-done", "");
	figure.innerHTML = svg;
	drawn.set(figure, { source, theme });
	return figure;
}

function claimBlocks(root) {
	return [...root.querySelectorAll("code.language-mermaid, pre.mermaid")]
		.filter((element) => !element.closest("[data-mermaid-done]"))
		.map((element) => {
			const host = element.closest("pre") || element;
			host.setAttribute("data-mermaid-done", "");
			return { host, source: element.textContent || "" };
		});
}

function figuresInOldTheme(root) {
	const theme = getTheme();
	return [...root.querySelectorAll(".mermaid-figure")]
		.filter((figure) => drawn.has(figure) && drawn.get(figure).theme !== theme)
		.map((figure) => ({ host: figure, source: drawn.get(figure).source }));
}

/**
 * Find mermaid blocks inside `root` and replace each with its SVG. Handles both
 * `<pre><code class="language-mermaid">` and the wiki renderer's `<pre class="mermaid">`.
 * Idempotent per element; a block that cannot render shows its source plus an error chip.
 * A figure drawn in another theme is drawn again.
 */
export async function renderMermaidIn(root) {
	if (!root) return;
	// Claim the blocks before the first await so a re-entrant call (content watcher firing
	// mid-load) cannot pick up the same ones.
	const targets = [...claimBlocks(root), ...figuresInOldTheme(root)];
	if (!targets.length) return;

	let mermaid;
	try {
		mermaid = await getMermaid();
	} catch (error) {
		for (const { host, source } of targets) {
			host.replaceWith(formatFailure(source, error.message || "mermaid failed to load"));
		}
		return;
	}

	for (const { host, source } of targets) {
		if (!host.isConnected) continue;
		host.replaceWith(await drawFigure(mermaid, source));
	}
}
