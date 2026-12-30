import { computed, ref, shallowRef, watch } from "vue";
import { dialog, toast, useCall } from "frappe-ui";
import { errorText } from "@/utils/format";
import { send } from "@/utils/send";
import { groupsFor, moveNode, placeOf } from "@/utils/treeMoves";

const TOP = "top";

// Renames and moves of wiki pages by hand. `saved` holds the pages as the server has them, `top`
// the id of the group above them, and `fixed` the pages that cannot leave their group. A move shows in `nodes` at once, and the tree goes back
// to `saved` when the server refuses it. `onChanged` reloads the pages.
export function useWikiEdits({ saved, top, fixed, onChanged }) {
	const moves = shallowRef([]);
	const nodes = computed(() => moves.value.reduce(moveNode, saved.value));
	// What a screen reader hears after a move by keyboard, which shows no toast.
	const announcement = ref("");
	const moveCall = editCall("move");
	const renameCall = editCall("rename");
	let unsent = 0;
	let queue = Promise.resolve();

	watch(
		saved,
		() => {
			if (!unsent) moves.value = [];
		},
		{ flush: "sync" }
	);

	// Moves go out one by one, because each counts on the place the one before it left.
	function move(change) {
		moves.value = [...moves.value, change];
		unsent += 1;
		const sent = queue.then(() => post(change));
		queue = sent.catch(() => {});
		return sent;
	}

	async function post(change) {
		// An earlier move failed, so the place this one asks for may be gone.
		if (!moves.value.includes(change)) {
			unsent -= 1;
			return false;
		}
		await send(moveCall, {
			wiki_document: change.name,
			new_parent: change.parent || top.value,
			index: change.index,
		});
		unsent -= 1;
		const { error } = moveCall;
		if (error) moves.value = [];
		if (error || !unsent) onChanged();
		if (error) throw new Error(errorText(error, "Could not move the page. Try again."));
		return true;
	}

	async function moveWithUndo(change) {
		const { title } = findNode(nodes.value, change.name);
		const before = placeOf(nodes.value, change.name);
		if (!(await move(change))) return;
		const undo = { name: change.name, parent: before.parent, index: before.index };
		toast.success(`Moved “${title}”`, {
			action: { label: "Undo", onClick: () => tryMove(undo) },
		});
	}

	async function tryMove(change, run = move) {
		try {
			await run(change);
			return true;
		} catch (error) {
			toast.error(error.message);
			return false;
		}
	}

	function canStep(name, by) {
		const place = placeOf(nodes.value, name);
		return Boolean(place) && place.index + by >= 0 && place.index + by < place.count;
	}

	// Resolves to false when the server refused the move.
	async function step(name, by) {
		if (!canStep(name, by)) return true;
		const { parent, index, count } = placeOf(nodes.value, name);
		const { title } = findNode(nodes.value, name);
		announcement.value = `${title}, ${index + by + 1} of ${count}`;
		return tryMove({ name, parent, index: index + by });
	}

	function canDrop({ name, parent }) {
		return !fixed.value.includes(name) || placeOf(nodes.value, name)?.parent === parent;
	}

	function destinations(name) {
		if (fixed.value.includes(name)) return [];
		const groups = groupsFor(nodes.value, name).map(({ name: value, title, path }) => ({
			value,
			label: title,
			description: path.join(" / ") || undefined,
		}));
		const atTop = placeOf(nodes.value, name)?.parent == null;
		return atTop ? groups : [{ value: TOP, label: "Top level" }, ...groups];
	}

	// `onClosed` gets the page once the dialog is gone, moved or not.
	function askWhereTo({ name, title }, onClosed) {
		dialog.prompt({
			title: `Move “${title}”`,
			fields: [
				{
					name: "parent",
					type: "combobox",
					label: "Group",
					placeholder: "Find a group",
					required: true,
					description: "It goes to the end of the group.",
					options: destinations(name),
				},
			],
			confirmLabel: "Move",
			async onConfirm({ values }) {
				const parent = values.parent === TOP ? null : values.parent;
				const group = parent && findNode(nodes.value, parent);
				const pages = (parent ? group.children : nodes.value) || [];
				await moveWithUndo({ name, parent, index: pages.length });
				onClosed(name);
			},
			onCancel: () => onClosed(name),
		});
		// The dialog puts the focus in a text field, but not in a combobox.
		setTimeout(() => document.querySelector("[role=dialog] [role=combobox]")?.focus());
	}

	function askNewTitle({ name, title, node }, onClosed) {
		dialog.prompt({
			title: node.is_group ? "Rename group" : "Rename page",
			fields: [
				{
					name: "title",
					label: "Title",
					required: true,
					defaultValue: title,
					description: "Its address stays the same, so links to it keep working.",
				},
			],
			confirmLabel: "Rename",
			async onConfirm({ values }) {
				const renamed = await send(renameCall, {
					wiki_document: name,
					title: values.title,
				});
				if (renameCall.error)
					throw new Error(
						errorText(renameCall.error, "Could not rename the page. Try again.")
					);
				toast.success(renamedText(renamed));
				onChanged();
				onClosed(name);
			},
			onCancel: () => onClosed(name),
		});
	}

	return {
		nodes,
		announcement,
		moveTo: (change) => tryMove(change, moveWithUndo),
		canStep,
		canDrop,
		step,
		destinations,
		askWhereTo,
		askNewTitle,
	};
}

function renamedText({ title, links_updated: pages }) {
	const done = `Renamed to “${title}”`;
	if (!pages.length) return done;
	const where = pages.length === 1 ? pages[0] : `${pages.length} pages`;
	return `${done}, also in the links on ${where}`;
}

function findNode(nodes, name) {
	for (const node of nodes) {
		const found = node.name === name ? node : findNode(node.children || [], name);
		if (found) return found;
	}
	return null;
}

function editCall(method) {
	return useCall({
		url: `/api/v2/method/wikify.api.page_edits.${method}`,
		method: "POST",
		immediate: false,
	});
}
