<script setup>
import { computed } from "vue";
import { Badge, Tooltip } from "frappe-ui";

const props = defineProps({
	tags: { type: Array, default: () => [] },
	maxTwoChars: { type: Number, default: 28 },
	maxVisible: { type: Number, default: null },
	size: { type: String, default: "md" },
	interactive: { type: Boolean, default: false },
});

const emit = defineEmits(["select", "auxselect"]);

const visible = computed(() => {
	const list = props.tags || [];
	if (!list.length) return { shown: [], overflow: 0 };
	if (props.maxVisible != null) {
		return {
			shown: list.slice(0, props.maxVisible),
			overflow: Math.max(0, list.length - props.maxVisible),
		};
	}
	if (list.length >= 2 && list[0].label.length + list[1].label.length <= props.maxTwoChars) {
		return { shown: list.slice(0, 2), overflow: list.length - 2 };
	}
	return { shown: list.slice(0, 1), overflow: list.length - 1 };
});

function tagKey(tag) {
	return tag.key || tag.name || tag.label;
}
</script>

<template>
	<Tooltip
		v-if="(tags || []).length"
		placement="bottom"
		:hover-delay="0.2"
		:disabled="visible.overflow === 0"
		arrow-class="fill-surface-base"
	>
		<span
			class="flex min-w-0 max-w-full flex-nowrap items-center gap-1 overflow-hidden"
			:class="interactive && 'relative z-10 cursor-pointer'"
			@click="interactive && emit('select', $event)"
			@auxclick.middle="interactive && emit('auxselect', $event)"
		>
			<Badge
				v-for="tag in visible.shown"
				:key="tagKey(tag)"
				theme="gray"
				variant="subtle"
				:size="size"
				class="min-w-0 max-w-full"
			>
				<span class="truncate">{{ tag.label }}</span>
			</Badge>
			<Badge
				v-if="visible.overflow > 0"
				:label="`+${visible.overflow}`"
				theme="gray"
				variant="subtle"
				:size="size"
				class="shrink-0"
			/>
		</span>

		<template #body>
			<div
				class="w-max max-w-[280px] rounded-5 border border-outline-gray-2 bg-surface-base p-2.5 shadow-lg"
			>
				<p class="mb-1.5 text-[11px] font-medium text-ink-gray-5">
					{{ tags.length }} tags
				</p>
				<div class="flex flex-wrap gap-1">
					<Badge
						v-for="tag in tags"
						:key="tagKey(tag)"
						theme="gray"
						variant="subtle"
						size="sm"
					>
						{{ tag.label }}
					</Badge>
				</div>
			</div>
		</template>
	</Tooltip>
</template>
