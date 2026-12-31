// Where a page can go in the tree, and the tree after it went there. A move is
// { name, parent, index }: `parent` is null at the top, and `index` counts the pages of the
// new parent without the moved one.
import { allNodes } from "./wikiTree.js";

const LEVEL_STEP = 12;

export function placeOf(nodes, name, parent = null) {
	const index = nodes.findIndex((node) => node.name === name);
	if (index !== -1) return { parent, index, count: nodes.length };
	for (const node of nodes) {
		const place = placeOf(node.children || [], name, node.name);
		if (place) return place;
	}
	return null;
}

export function moveNode(nodes, { name, parent, index }) {
	const all = allNodes(nodes);
	const moved = all.find((node) => node.name === name);
	const inside = moved && allNodes([moved]).some((node) => node.name === parent);
	if (!moved || inside || (parent && !all.some((node) => node.name === parent))) return nodes;
	const place = (siblings, owner) => {
		const placed = siblings
			.filter((node) => node.name !== name)
			.map((node) => ({ ...node, children: place(node.children || [], node.name) }));
		if (owner === parent) placed.splice(index, 0, moved);
		return placed;
	};
	return place(nodes, null);
}

// The groups a page can move into, as { name, title, path }. Its own group is left out.
export function groupsFor(nodes, name) {
	const from = placeOf(nodes, name)?.parent;
	const groups = [];
	const walk = (siblings, path) => {
		for (const node of siblings) {
			if (node.name === name) continue;
			if (node.is_group && node.name !== from)
				groups.push({ name: node.name, title: node.title, path });
			walk(node.children || [], [...path, node.title]);
		}
	};
	walk(nodes, []);
	return groups;
}

// Where a dragged row lands. `over` is the row under the pointer, `ratio` how far down that row
// the pointer is (0 to 1), and `dx` how far it moved sideways, which picks the level when a gap
// has more than one. Returns the move with { level, row, edge } to draw it, or null when the
// page would stay where it is.
export function dropTarget(rows, name, { over, ratio, dx = 0 }) {
	const start = rows.findIndex((row) => row.name === name);
	if (start === -1) return null;
	const dragged = rows[start];
	const next = rows.findIndex((row, index) => index > start && row.level <= dragged.level);
	const end = next === -1 ? rows.length : next;
	const rest = rows.filter((_row, index) => index < start || index >= end);
	const target = rest.find((row) => row.name === over);
	if (!target) return dropInGap(rest, start, dragged, dx);

	const at = rest.indexOf(target);
	if (!target.node.is_group) return dropInGap(rest, ratio < 0.5 ? at : at + 1, dragged, dx);
	if (ratio < 0.25) return dropInGap(rest, at, dragged, dx);
	if (ratio > 0.75) return dropInGap(rest, at + 1, dragged, dx);
	const pages = (target.node.children || []).filter((child) => child.name !== name);
	if (dragged.parent === target.name && dragged.position > pages.length) return null;
	return {
		name,
		parent: target.name,
		index: pages.length,
		level: target.level + 1,
		row: target.name,
		edge: "inside",
	};
}

function dropInGap(rest, gap, dragged, dx) {
	const above = rest[gap - 1];
	const below = rest[gap];
	if (!above && !below) return null;
	const deepest = above ? above.level + (above.node.is_group && above.expanded ? 1 : 0) : 1;
	const wanted = dragged.level + Math.round(dx / LEVEL_STEP);
	const level = Math.max(below?.level || 1, Math.min(wanted, deepest));
	const before = rest.slice(0, gap);
	const parent = level === 1 ? null : before.findLast((row) => row.level === level - 1).name;
	const index = before.filter((row) => row.parent === parent).length;
	if (parent === dragged.parent && index === dragged.position - 1) return null;
	return {
		name: dragged.name,
		parent,
		index,
		level,
		row: above ? above.name : below.name,
		edge: above ? "after" : "before",
	};
}
