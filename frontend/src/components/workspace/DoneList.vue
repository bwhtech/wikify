<script setup>
import { Button, Tooltip, dayjsLocal } from "frappe-ui";
import { moveRowFocus } from "@/components/review/rowFocus";
import { ago } from "@/utils/format";

defineProps({
	decisions: { type: Array, required: true },
	readOnly: { type: Boolean, default: false },
	// Name of the decision that is being undone.
	undoing: { type: String, default: null },
});
const emit = defineEmits(["open", "undo"]);

function decisionLabel(decision) {
	if (decision.action === "accepted") return "Marked as fine";
	return decision.outcome || "Fix applied";
}

// The title of a change made from chat or in bulk already is its outcome.
function titleSaysAll(decision) {
	return ["chat", "bulk"].includes(decision.issue_code);
}
</script>

<template>
	<div class="overflow-y-auto overscroll-contain p-1.5" @keydown="moveRowFocus">
		<div
			v-for="decision in decisions"
			:key="decision.name"
			class="group flex min-h-9 items-center gap-2.5 rounded-4 px-2.5 py-1 hover:bg-surface-gray-1 has-[[data-spot]:active]:bg-surface-gray-2 touch:min-h-11"
		>
			<span class="lucide-check size-3.5 shrink-0 text-ink-gray-4" aria-hidden="true" />
			<button
				v-if="decision.exists || decision.chat"
				data-spot
				:data-spot-id="decision.issue_id"
				class="min-w-0 flex-1 rounded-1 text-left text-base leading-5 text-ink-gray-6 hover:text-ink-gray-8 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-outline-gray-3 touch:min-h-11"
				:title="decision.issue_title"
				@click="emit('open', decision)"
			>
				<span class="line-clamp-2 [overflow-wrap:anywhere]">{{
					decision.issue_title
				}}</span>
				<span v-if="decision.chat" class="sr-only">Opens the chat.</span>
			</button>
			<span
				v-else
				class="line-clamp-2 min-w-0 flex-1 text-base leading-5 text-ink-gray-6 [overflow-wrap:anywhere]"
				:title="decision.issue_title"
			>
				{{ decision.issue_title }}
			</span>
			<span
				v-if="decision.chat"
				class="lucide-message-square size-3.5 shrink-0 text-ink-gray-4 [@media(hover:hover)]:opacity-0 group-hover:opacity-100 group-has-[[data-spot]:focus-visible]:opacity-100"
				aria-hidden="true"
			/>
			<Tooltip v-if="decision.changed" text="Changed since you reviewed it">
				<span
					class="lucide-triangle-alert size-3.5 shrink-0 text-ink-amber-6"
					role="img"
					aria-label="Changed since you reviewed it"
				/>
			</Tooltip>
			<span
				v-if="!titleSaysAll(decision)"
				class="hidden w-[38%] shrink-0 truncate text-sm leading-5 text-ink-gray-5 sm:block"
				:title="decisionLabel(decision)"
			>
				{{ decisionLabel(decision) }}
			</span>
			<span
				class="w-8 shrink-0 text-right text-sm tabular-nums text-ink-gray-4"
				:title="dayjsLocal(decision.creation).fromNow()"
			>
				{{ ago(decision.creation) }}
			</span>
			<div class="w-7 shrink-0 touch:w-10">
				<Button
					v-if="decision.can_undo && !readOnly"
					variant="ghost"
					size="sm"
					icon="lucide-undo-2"
					label="Undo"
					class="[@media(hover:hover)]:opacity-0 focus-visible:opacity-100 group-hover:opacity-100 touch:size-10"
					:class="undoing === decision.name && '[@media(hover:hover)]:opacity-100'"
					:loading="undoing === decision.name"
					@click="emit('undo', decision.name)"
				/>
			</div>
		</div>
		<div
			v-if="!decisions.length"
			class="flex h-full flex-col items-center justify-center gap-2 px-2.5 text-center"
		>
			<span class="lucide-circle-check size-5 text-ink-gray-4" aria-hidden="true" />
			<p class="text-p-sm text-ink-gray-6">Spots you fix or mark as fine show up here.</p>
		</div>
	</div>
</template>
