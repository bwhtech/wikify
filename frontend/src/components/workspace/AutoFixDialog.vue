<script setup>
import { computed, ref } from "vue";
import { Badge, Button, Dialog, toast, useCall } from "frappe-ui";
import { reviewCall } from "@/components/review/calls";
import { autoFixText } from "@/components/review/copy";
import { issueLocation } from "@/components/review/meta";
import { errorText, plural } from "@/utils/format";
import { send } from "@/utils/send";

const props = defineProps({ importName: { type: String, required: true } });
const emit = defineEmits(["started", "changed", "closed"]);

const planCall = useCall({
	url: "/api/v2/method/wikify.api.review.get_auto_fix_plan",
	method: "GET",
	params: () => ({ import_name: props.importName }),
	immediate: false,
});
const fixAllCall = reviewCall("fix_all");
const open = ref(false);
const plan = computed(() => planCall.data);
// Every fix needs AI, and AI work is stopped, so a run would fix nothing.
const cannotRun = computed(
	() => Boolean(plan.value?.ai_stopped) && plan.value.spots.every((spot) => spot.uses_ai)
);
const title = computed(() => {
	if (!plan.value) return "";
	const { spots, open: total } = plan.value;
	return spots.length === total
		? `Auto-fix ${plural(total, "spot")}?`
		: `Auto-fix ${spots.length} of ${plural(total, "open spot")}?`;
});

async function ask() {
	await planCall.reload();
	if (planCall.error) {
		toast.error(
			errorText(planCall.error, "Could not check what Auto-fix would do. Try again.")
		);
		return;
	}
	if (plan.value.spots.length) {
		open.value = true;
		return;
	}
	toast.info("No open spot has a fix to run.");
	emit("changed");
}

async function start() {
	await send(fixAllCall, { import_name: props.importName });
	if (fixAllCall.error) {
		toast.error(errorText(fixAllCall.error, "Could not start Auto-fix"));
		return;
	}
	open.value = false;
	emit("started", fixAllCall.data.count);
}

const loading = computed(() => planCall.loading);
defineExpose({ ask, loading });
</script>

<template>
	<Dialog v-model:open="open" :title="title" size="lg" @after-leave="emit('closed')">
		<div v-if="plan" class="space-y-3">
			<p class="text-p-base text-ink-gray-7">{{ autoFixText(plan) }}</p>
			<ul
				class="max-h-[min(19.5rem,40dvh)] divide-y divide-outline-gray-1 overflow-y-auto overscroll-contain rounded-4 border border-outline-gray-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
				tabindex="0"
				aria-label="Spots to fix"
			>
				<li
					v-for="spot in plan.spots"
					:key="spot.id"
					class="flex items-start gap-3 px-3 py-2"
				>
					<div class="min-w-0 flex-1 [overflow-wrap:anywhere]">
						<p class="text-p-sm text-ink-gray-8">{{ spot.title }}</p>
						<p
							class="flex flex-wrap items-center gap-x-2 gap-y-1 text-p-sm text-ink-gray-5"
						>
							{{ spot.fix }}
							<Badge
								v-if="spot.uses_ai"
								label="Uses AI"
								theme="gray"
								variant="subtle"
								size="sm"
							/>
						</p>
					</div>
					<span class="shrink-0 text-p-sm tabular-nums text-ink-gray-5">
						{{ issueLocation(spot) }}
					</span>
				</li>
			</ul>
			<p class="text-p-sm text-ink-gray-6">
				You can undo a change to the wiki from Done, until the page changes again.
			</p>
		</div>
		<template #actions>
			<div class="flex flex-row-reverse gap-2">
				<Button
					variant="solid"
					class="touch:h-10 max-sm:flex-1"
					label="Auto-fix"
					:disabled="cannotRun"
					:loading="fixAllCall.loading"
					@click="start"
				/>
				<Button
					class="touch:h-10 max-sm:flex-1"
					label="Cancel"
					:disabled="fixAllCall.loading"
					@click="open = false"
				/>
			</div>
		</template>
	</Dialog>
</template>
