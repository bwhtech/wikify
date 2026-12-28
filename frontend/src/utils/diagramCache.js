/** Keeps the SVG of the diagrams used last, up to `limit`. */
export class DiagramCache {
	#entries = new Map();

	constructor(limit) {
		this.limit = limit;
	}

	/** The SVG for `key`, with `id` as its id. `render` runs only when no SVG is kept. */
	async svgFor(key, id, render) {
		const entry = this.#entries.get(key) || { id, svg: await render() };
		this.#entries.delete(key);
		this.#entries.set(key, entry);
		if (this.#entries.size > this.limit) {
			this.#entries.delete(this.#entries.keys().next().value);
		}
		// Mermaid builds its marker and style ids from the id of the SVG.
		return entry.svg.replaceAll(entry.id, id);
	}
}
