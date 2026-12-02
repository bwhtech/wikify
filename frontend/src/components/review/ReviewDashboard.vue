<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import {
	Alert,
	Badge,
	Button,
	Progress,
	Skeleton,
	TabButtons,
	dayjs,
	dialog,
	toast,
	useCall,
} from "frappe-ui";
import { CATEGORIES, issueLocation, severityBadge } from "@/components/review/meta";
import { useSocket } from "@/socket";

const props = defineProps({
	importName: { type: String, required: true },
	review: { type: Object, default: null },
	issues: { type: Array, default: () => [] },
	loading: { type: Boolean, default: false },
});
const emit = defineEmits(["open", "preview", "changed"]);

const summary = computed(() => props.review?.summary);
const kpis = computed(() => {
	const s = summary.value;
	return [
		{ label: "Pages", value: s.pages },
		{ label: "Needs review", value: s.open },
		{ label: "Blocks publish", value: s.blocks, danger: s.blocks > 0 },
	];
});

const tab = ref("open");
const tabOptions = computed(() => [
	{ label: `Open ${summary.value?.open ?? 0}`, value: "open" },
	{ label: `Done ${summary.value?.reviewed ?? 0}`, value: "done" },
]);

const groups = computed(() =>
	Object.entries(CATEGORIES)
		.map(([key, meta]) => ({
			key,
			...meta,
			items: props.issues.filter((i) => i.category === key),
		}))
		.filter((g) => g.items.length)
);

const undoCall = useCall({
	url: "/api/v2/method/wikify.api.review.undo",
	method: "POST",
	immediate: false,
});
const undoing = ref(null);

async function undo(decision) {
	undoing.value = decision.name;
	await undoCall.submit({ import_name: props.importName, decision: decision.name });
	undoing.value = null;
	if (undoCall.error) {
		toast.error(undoCall.error.messages?.[0] || "Could not undo the fix");
		return;
	}
	toast.success("Fix undone");
	emit("changed");
}

const fixAllCall = useCall({
	url: "/api/v2/method/wikify.api.review.fix_all",
	method: "POST",
	immediate: false,
});
const fixing = ref(null);
watch(
	() => props.review?.fixing,
	(running) => {
		if (running && !fixing.value) fixing.value = { done: 0, total: summary.value.fixable };
	},
	{ immediate: true }
);

function confirmFixAll() {
	const count = summary.value.fixable;
	const spots = count === 1 ? "1 spot" : `${count} spots`;
	dialog.confirm({
		title: `Fix ${spots}?`,
		message: `Wikify applies the suggested fix to ${spots}.`,
		confirmLabel: "Fix all",
		async onConfirm() {
			await fixAllCall.submit({ import_name: props.importName });
			if (fixAllCall.error)
				throw new Error(fixAllCall.error.messages?.[0] || "Could not start Fix all");
			fixing.value = { done: 0, total: fixAllCall.data.count };
		},
	});
}

function onFixProgress(payload) {
	if (payload.import !== props.importName) return;
	emit("changed");
	if (payload.done < payload.total) {
		fixing.value = { done: payload.done, total: payload.total };
		return;
	}
	fixing.value = null;
	toast.success(`Fixed ${payload.fixed} of ${payload.total} spots`);
}

const socket = useSocket();
onMounted(() => socket?.on("wikify_review_fix_all", onFixProgress));
onUnmounted(() => socket?.off("wikify_review_fix_all", onFixProgress));

function decisionLabel(decision) {
	if (decision.action === "accepted") return "Marked as fine";
	return decision.outcome || "Fix applied";
}
</script>

<template>
	<div class="mx-auto w-full max-w-[44rem] space-y-6 px-3 pt-5 pb-10 sm:px-5">
		<template v-if="loading">
			<Skeleton class="h-6 w-2/3 rounded" />
			<Skeleton class="h-20 w-full rounded" />
			<Skeleton class="h-24 w-full rounded" />
			<Skeleton class="h-64 w-full rounded" />
		</template>

		<template v-else-if="summary">
			<div
				class="grid grid-cols-3 divide-x divide-outline-gray-2 rounded-md border border-outline-gray-1 py-4"
			>
				<div
					v-for="kpi in kpis"
					:key="kpi.label"
					class="flex flex-col justify-between px-4"
				>
					<p class="text-sm text-ink-gray-5">{{ kpi.label }}</p>
					<p
						class="mt-1.5 text-2xl font-semibold tabular-nums"
						:class="kpi.danger ? 'text-ink-red-5' : 'text-ink-gray-9'"
					>
						{{ kpi.value }}
					</p>
				</div>
			</div>

			<Alert
				v-if="review.read_only"
				theme="blue"
				:dismissible="false"
				title="Published"
				description="Edit pages in the Wiki app."
			/>

			<section class="space-y-4">
				<div class="flex flex-wrap items-center gap-2">
					<h2 class="mr-auto text-lg font-semibold text-ink-gray-8">Review queue</h2>
					<Button
						v-if="!review.read_only && (summary.fixable || fixing)"
						icon-left="lucide-wand-sparkles"
						:label="fixing ? 'Fixing' : `Fix all (${summary.fixable})`"
						:loading="Boolean(fixing)"
						@click="confirmFixAll"
					/>
					<TabButtons v-model="tab" :options="tabOptions" />
				</div>
				<div
					v-if="fixing"
					class="space-y-2 rounded-md border border-outline-gray-1 px-4 py-3"
					role="status"
				>
					<p class="text-sm text-ink-gray-7">
						Fixing spots: {{ fixing.done }} of {{ fixing.total }} done
					</p>
					<Progress
						:value="fixing.total ? (fixing.done / fixing.total) * 100 : 0"
						size="sm"
					/>
				</div>

				<template v-if="tab === 'open'">
					<div
						v-if="!groups.length"
						class="flex flex-col items-center justify-center gap-3 py-16 text-center"
					>
						<div class="rounded-full bg-surface-gray-2 p-3 text-ink-gray-5">
							<span class="lucide-circle-check size-6" aria-hidden="true" />
						</div>
						<p class="text-base text-ink-gray-7">Nothing left to review</p>
						<p class="text-sm text-ink-gray-5">
							The wiki matches the PDF. Publish it when you are ready.
						</p>
					</div>

					<div v-for="group in groups" :key="group.key" class="space-y-1.5">
						<div class="flex items-center gap-2 px-1">
							<span
								:class="group.icon"
								class="size-4 text-ink-gray-5"
								aria-hidden="true"
							/>
							<h3 class="text-base font-medium text-ink-gray-8">
								{{ group.label }}
							</h3>
							<span class="text-sm tabular-nums text-ink-gray-5">{{
								group.items.length
							}}</span>
						</div>
						<div class="rounded-md border border-outline-gray-1">
							<button
								v-for="issue in group.items"
								:key="issue.id"
								class="flex w-full flex-wrap items-center gap-x-4 gap-y-1 border-b border-outline-gray-1 px-4 py-2.5 text-left last:border-b-0 hover:bg-surface-gray-2 sm:flex-nowrap"
								@click="emit('open', issue.id)"
								@mouseenter="emit('preview', issue)"
							>
								<span
									class="w-20 shrink-0 whitespace-nowrap text-sm tabular-nums text-ink-gray-5"
									>{{ issueLocation(issue) }}</span
								>
								<span class="min-w-0 flex-1">
									<span class="block truncate text-base text-ink-gray-8">{{
										issue.title
									}}</span>
									<span
										v-if="issue.target.section"
										class="mt-0.5 block truncate text-sm text-ink-gray-5"
										>{{ issue.target.section }}</span
									>
								</span>
								<span
									v-if="issue.suggested"
									class="hidden w-48 shrink-0 items-center gap-1.5 text-sm text-ink-gray-6 2xl:flex"
								>
									<span
										class="lucide-sparkles size-3.5 shrink-0 text-ink-gray-4"
										aria-hidden="true"
									/>
									<span class="truncate">{{ issue.suggested }}</span>
								</span>
								<span class="flex w-28 shrink-0 justify-end">
									<Badge v-bind="severityBadge(issue)" variant="subtle" />
								</span>
							</button>
						</div>
					</div>
				</template>

				<template v-else>
					<p
						v-if="!review.reviewed.length"
						class="py-16 text-center text-base text-ink-gray-7"
					>
						Nothing done yet. Spots you fix or mark as fine show up here.
					</p>
					<div v-else class="rounded-md border border-outline-gray-1">
						<div
							v-for="decision in review.reviewed"
							:key="decision.name"
							class="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-outline-gray-1 px-4 py-2.5 last:border-b-0 sm:flex-nowrap"
						>
							<div class="min-w-0 flex-1">
								<button
									v-if="decision.exists"
									class="block max-w-full truncate text-left text-base text-ink-gray-8 hover:underline"
									@click="emit('open', decision.issue_id)"
								>
									{{ decision.issue_title }}
								</button>
								<p v-else class="truncate text-base text-ink-gray-8">
									{{ decision.issue_title }}
								</p>
								<p class="mt-0.5 truncate text-sm text-ink-gray-5">
									{{ decisionLabel(decision) }} ·
									{{ dayjs(decision.creation).fromNow() }}
									<span v-if="decision.changed" class="text-ink-amber-6">
										· Changed since you reviewed it</span
									>
								</p>
							</div>
							<Button
								v-if="decision.can_undo && !review.read_only"
								size="sm"
								icon-left="lucide-undo-2"
								label="Undo"
								:loading="undoing === decision.name"
								@click="undo(decision)"
							/>
						</div>
					</div>
				</template>
			</section>
		</template>
	</div>
</template>
