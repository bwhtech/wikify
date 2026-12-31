<script setup>
import { reactive } from "vue";
import { Button, LoadingIndicator, Progress, dayjs, dayjsLocal } from "frappe-ui";
import StepDetail from "@/components/activity/StepDetail.vue";
import { canWriteImport } from "@/data/permissions";
import { duration } from "@/utils/format";

const canWrite = canWriteImport();

defineProps({ runs: { type: Array, required: true } });
const emit = defineEmits(["show-raw", "retry", "open-page"]);

const open = reactive({});

const ICONS = {
	read: "lucide-scan-text",
	improve: "lucide-wand-sparkles",
	sections: "lucide-list-tree",
	tags: "lucide-tags",
	build: "lucide-book-open",
	fix_all: "lucide-wand-sparkles",
	fixed: "lucide-check",
	fine: "lucide-circle-check",
	undo: "lucide-undo-2",
	assistant: "lucide-sparkles",
	edit: "lucide-pencil",
	publish: "lucide-globe",
	cancel: "lucide-circle-stop",
	earlier: "lucide-history",
	error: "lucide-circle-x",
};

const circle = {
	done: "bg-surface-gray-2 text-ink-gray-6",
	warn: "bg-surface-amber-2 text-ink-amber-5",
	error: "bg-surface-red-2 text-ink-red-5",
	running: "bg-surface-blue-2 text-ink-blue-5",
	pending: "border border-dashed border-outline-gray-3 text-ink-gray-4",
};

function onStep(step) {
	if (step.detail) open[step.id] = !open[step.id];
	else if (step.chat) window.flow.open({ session: step.chat });
}

function took(step) {
	const text = duration(step.start, step.end);
	return text === "0s" ? "" : text;
}

function progressText(step) {
	const { done, total } = step.progress;
	const unit =
		step.id.endsWith("-sort") || step.id.endsWith("-tags")
			? "Section"
			: step.id.endsWith("-fixing")
			? "Spot"
			: "Page";
	const text = `${unit} ${done} of ${total}`;
	if (done < 3 || !step.start) return text;
	const left = (dayjs().diff(dayjsLocal(step.start), "second") / done) * (total - done);
	return left >= 60 ? `${text} · about ${Math.round(left / 60)} min left` : text;
}
</script>

<template>
	<div class="space-y-8">
		<section v-for="run in runs" :key="run.id" :aria-label="run.title">
			<div class="mb-3 flex flex-wrap items-baseline gap-x-2">
				<h3 class="text-base-semibold text-ink-gray-8">{{ run.title }}</h3>
				<span class="text-sm text-ink-gray-5">
					{{ run.by }} · {{ dayjsLocal(run.when).format("D MMM, HH:mm") }}
				</span>
			</div>
			<ol>
				<li
					v-for="(step, index) in run.steps"
					:key="step.id"
					class="relative flex gap-3 pb-2"
				>
					<span
						v-if="index < run.steps.length - 1"
						class="absolute top-9 bottom-0 left-[15px] w-px bg-surface-gray-3"
						aria-hidden="true"
					/>
					<span
						class="mt-0.5 grid size-8 shrink-0 place-items-center rounded-full"
						:class="circle[step.status]"
					>
						<LoadingIndicator v-if="step.status === 'running'" class="size-4" />
						<span v-else class="size-4" :class="ICONS[step.icon]" aria-hidden="true" />
					</span>

					<div class="min-w-0 flex-1">
						<component
							:is="step.detail || step.chat ? 'button' : 'div'"
							:type="step.detail || step.chat ? 'button' : undefined"
							class="flex w-full items-start gap-3 rounded-4 px-2 py-1.5 text-left"
							:class="
								(step.detail || step.chat) &&
								'hover:bg-surface-gray-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3'
							"
							:aria-expanded="step.detail ? Boolean(open[step.id]) : undefined"
							@click="onStep(step)"
						>
							<div class="min-w-0 flex-1">
								<p
									class="text-base [overflow-wrap:anywhere]"
									:class="
										step.status === 'pending'
											? 'text-ink-gray-5'
											: 'text-ink-gray-8'
									"
								>
									{{ step.title }}
								</p>
								<p
									v-if="step.summary"
									class="mt-0.5 text-sm text-ink-gray-5 [overflow-wrap:anywhere]"
								>
									{{ step.summary }}
								</p>
								<p v-if="step.note" class="mt-0.5 text-sm text-ink-amber-5">
									{{ step.note }}
								</p>
								<p
									v-if="step.error"
									class="mt-0.5 text-sm text-ink-red-5 [overflow-wrap:anywhere]"
								>
									{{ step.error }}
								</p>
							</div>
							<span
								class="shrink-0 pt-0.5 text-right text-sm tabular-nums text-ink-gray-5"
								:title="
									step.start && dayjsLocal(step.start).format('D MMM, HH:mm:ss')
								"
							>
								{{ took(step) }}
							</span>
							<span
								v-if="step.detail"
								class="mt-0.5 size-4 shrink-0 text-ink-gray-5"
								:class="
									open[step.id] ? 'lucide-chevron-down' : 'lucide-chevron-right'
								"
								aria-hidden="true"
							/>
							<template v-else-if="step.chat">
								<span class="sr-only">Opens the chat.</span>
								<span
									class="lucide-message-square mt-0.5 size-4 shrink-0 text-ink-gray-4"
									aria-hidden="true"
								/>
							</template>
						</component>

						<div v-if="step.progress" class="px-2 pt-1 pb-2">
							<Progress
								:value="(step.progress.done / step.progress.total) * 100"
								size="sm"
							/>
							<p class="mt-1.5 text-sm tabular-nums text-ink-gray-5">
								{{ progressText(step) }}
							</p>
						</div>

						<div v-if="step.status === 'error'" class="flex gap-2 px-2 pt-1 pb-2">
							<Button
								v-if="step.retry && canWrite"
								variant="solid"
								size="sm"
								icon-left="lucide-rotate-ccw"
								label="Retry"
								@click="emit('retry')"
							/>
							<Button size="sm" label="Show details" @click="emit('show-raw')" />
						</div>

						<div v-if="open[step.id]" class="px-2 pt-1 pb-3">
							<StepDetail
								:detail="step.detail"
								@open-page="emit('open-page', $event)"
							/>
						</div>
					</div>
				</li>
			</ol>
		</section>
	</div>
</template>
