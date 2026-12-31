// The page tree as a flat list of visible rows. A node is { name, title, children }.

const INDENT = 12;
const FULL_INDENTS = 3;
const DEEP_INDENT = 6;
const MAX_INDENT = 60;

// `closed` holds the names of closed groups. A `query` keeps the pages whose title has the
// text, the groups above them, and everything inside a group that matches.
export function treeRows(nodes, { closed = new Set(), query = "" } = {}) {
	const kept = query.trim() ? matchingNames(nodes, query) : null;
	const rows = [];
	const walk = (siblings, parent, level) => {
		const visible = kept ? siblings.filter((node) => kept.has(node.name)) : siblings;
		visible.forEach((node, index) => {
			const children = node.children || [];
			const hasChildren = kept
				? children.some((child) => kept.has(child.name))
				: children.length > 0;
			const expanded = hasChildren && !closed.has(node.name);
			rows.push({
				node,
				name: node.name,
				title: node.title,
				parent,
				level,
				position: index + 1,
				siblings: visible.length,
				hasChildren,
				expanded,
			});
			if (expanded) walk(children, node.name, level + 1);
		});
	};
	walk(nodes, null, 1);
	return rows;
}

function matchingNames(nodes, query) {
	const wanted = plainText(query);
	const kept = new Set();
	const visit = (node, inMatch) => {
		const matches = inMatch || plainText(node.title).includes(wanted);
		const below = (node.children || []).map((child) => visit(child, matches));
		const keep = matches || below.includes(true);
		if (keep) kept.add(node.name);
		return keep;
	};
	nodes.forEach((node) => visit(node, false));
	return kept;
}

function plainText(text) {
	return (text || "")
		.normalize("NFKD")
		.replace(/\p{Diacritic}/gu, "")
		.toLowerCase()
		.replace(/\s+/g, " ")
		.trim();
}

// Names from the top group down to the node itself. Empty when the tree has no such node.
export function pathTo(nodes, name) {
	for (const node of nodes) {
		if (node.name === name) return [name];
		const below = pathTo(node.children || [], name);
		if (below.length) return [node.name, ...below];
	}
	return [];
}

export function allNodes(nodes) {
	return nodes.flatMap((node) => [node, ...allNodes(node.children || [])]);
}

export function groupNames(nodes) {
	return allNodes(nodes)
		.filter((node) => node.children?.length)
		.map((node) => node.name);
}

// What a key does on the focused row: { focus: name }, { toggle: name } or null.
export function keyAction(rows, name, key) {
	const index = rows.findIndex((row) => row.name === name);
	const row = rows[index];
	if (!row) return null;
	const focus = (target) => (target ? { focus: target.name } : null);
	switch (key) {
		case "ArrowDown":
			return focus(rows[index + 1]);
		case "ArrowUp":
			return focus(rows[index - 1]);
		case "Home":
			return focus(rows[0]);
		case "End":
			return focus(rows.at(-1));
		case "ArrowRight":
			if (!row.hasChildren) return null;
			return row.expanded ? focus(rows[index + 1]) : { toggle: name };
		case "ArrowLeft":
			if (row.expanded) return { toggle: name };
			return row.parent ? { focus: row.parent } : null;
		default:
			return null;
	}
}

// Wiki page name to its open spots, as { count, blocks }.
export function countSpots(issues) {
	const spots = new Map();
	for (const { severity, target } of issues) {
		if (!target.wiki_document) continue;
		const found = spots.get(target.wiki_document) || { count: 0, blocks: 0 };
		found.count += 1;
		if (severity === "blocks") found.blocks += 1;
		spots.set(target.wiki_document, found);
	}
	return spots;
}

// A closed group also counts the spots on the pages it hides.
export function rowSpots(row, spots) {
	const pages = row.hasChildren && !row.expanded ? allNodes([row.node]) : [row.node];
	const total = { count: 0, blocks: 0 };
	for (const { name } of pages) {
		total.count += spots.get(name)?.count || 0;
		total.blocks += spots.get(name)?.blocks || 0;
	}
	return total;
}

// Deep levels indent less, so a title keeps its room in the narrow column.
export function rowIndent(level) {
	const full = Math.min(level - 1, FULL_INDENTS) * INDENT;
	const deep = Math.max(level - 1 - FULL_INDENTS, 0) * DEEP_INDENT;
	return Math.min(full + deep, MAX_INDENT);
}
