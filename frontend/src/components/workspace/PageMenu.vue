<script setup>
import { computed } from "vue";
import { Button, Dropdown } from "frappe-ui";

const props = defineProps({
	// A row of WikiTree.
	row: { type: Object, required: true },
	// Whether Tab reaches the button. Only the row that holds the tree's tab stop has it.
	focusable: { type: Boolean, default: false },
	current: { type: Boolean, default: false },
	canMoveUp: { type: Boolean, default: false },
	canMoveDown: { type: Boolean, default: false },
	canMoveTo: { type: Boolean, default: false },
});
const emit = defineEmits(["edit", "rename", "step", "move-to"]);

const options = computed(() => [
	...(props.row.node.is_group
		? []
		: [{ label: "Edit text", icon: "lucide-pencil", onClick: () => emit("edit") }]),
	{ label: "Rename", icon: "lucide-text-cursor-input", onClick: () => emit("rename") },
	{
		label: "Move up",
		icon: "lucide-arrow-up",
		disabled: !props.canMoveUp,
		onClick: () => emit("step", -1),
	},
	{
		label: "Move down",
		icon: "lucide-arrow-down",
		disabled: !props.canMoveDown,
		onClick: () => emit("step", 1),
	},
	{
		label: "Move to...",
		icon: "lucide-corner-down-right",
		disabled: !props.canMoveTo,
		onClick: () => emit("move-to"),
	},
]);
</script>

<template>
	<span
		class="page-menu flex shrink-0 items-center rounded-4"
		:class="
			current
				? '[@media(hover:hover)_and_(pointer:fine)]:bg-surface-gray-3'
				: '[@media(hover:hover)_and_(pointer:fine)]:bg-surface-gray-2'
		"
		@click.stop
	>
		<Dropdown :options="options" align="end">
			<Button
				variant="ghost"
				size="sm"
				class="touch:-my-2 touch:-mr-2 touch:!size-11"
				icon="lucide-more-horizontal"
				:label="`Actions for ${row.title}`"
				:tabindex="focusable ? 0 : -1"
			/>
		</Dropdown>
	</span>
</template>

<style scoped>
/* With a mouse the button lies over the end of the row, so titles keep the whole column. */
@media (hover: hover) and (pointer: fine) {
	.page-menu {
		position: absolute;
		top: 50%;
		right: 2px;
		opacity: 0;
		transform: translateY(-50%);
	}
	[role="treeitem"]:hover .page-menu,
	[role="treeitem"]:focus-visible .page-menu,
	.page-menu:focus-within,
	.page-menu:has([data-state="open"]) {
		opacity: 1;
	}
}
</style>
